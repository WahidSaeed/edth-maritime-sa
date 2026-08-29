"""Spoofing vs jamming -- the Black Sea discriminator (build plan Section 4C).

"The Black Sea has one of the world's densest GNSS interference
environments. A naive spoof detector fires on nearly every vessel, all day."

This module implements the tech-doc design:

* a causal table -- only jamming-*caused* indicator classes get exculpated by
  the ambient field; jam-immune ones keep full weight inside a denial zone;
* the neighbourhood binomial likelihood-ratio test (High-High cluster =
  ambient, High-Low spatial outlier = adversarial);
* the range-free bearing-rate test against a fixed camera;
* cheap, demo-safe synthetic-track fingerprints (jitter autocorrelation, LSB
  quantisation, too-perfect kinematics);
* offline identity checks (delegated to :mod:`maritime_sa.identity`).

Everything returns :class:`~maritime_sa.ledger.LedgerTerm` s so it lands in
the Section 4F ledger with no new machinery.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Sequence

import numpy as np

from .ais import AisPositionReport, confesses_gnss_trouble
from .eo import Camera, EoTrack
from .geodesy import LatLon, angular_diff_deg, haversine_m, m_to_nm
from .identity import check_identity
from .interference import InterferenceSample
from .ledger import LedgerTerm, RejectedHypothesis, TermKind
from .weights import db as W, scale as W_scale


class AnomalyClass(str, Enum):
    FROZEN_POSITION = "frozen_position"
    POSITION_JUMP = "position_jump"
    DEGRADED_ACCURACY = "degraded_accuracy"
    ON_LAND = "on_land"
    DUPLICATE_MMSI = "duplicate_mmsi"
    INVALID_IDENTITY = "invalid_identity"
    IDENTITY_CHURN = "identity_churn"
    DIMENSION_MISMATCH = "dimension_mismatch"
    VELOCITY_CONTRADICTED = "velocity_contradicted_by_bearing"


# Tech-doc causal table. True => GNSS jamming can produce this on its own, so
# the ambient interference layer is allowed to exculpate it. False => the
# indicator is jamming-immune and keeps full weight inside a denial zone.
JAMMING_CAN_CAUSE: dict[AnomalyClass, bool] = {
    AnomalyClass.FROZEN_POSITION: True,
    AnomalyClass.POSITION_JUMP: True,
    AnomalyClass.DEGRADED_ACCURACY: True,
    AnomalyClass.ON_LAND: True,
    AnomalyClass.DUPLICATE_MMSI: False,
    AnomalyClass.INVALID_IDENTITY: False,
    AnomalyClass.IDENTITY_CHURN: False,
    AnomalyClass.DIMENSION_MISMATCH: False,
    AnomalyClass.VELOCITY_CONTRADICTED: False,
}


def is_jam_immune(cls: AnomalyClass) -> bool:
    return not JAMMING_CAN_CAUSE[cls]


# --------------------------------------------------------------------------
# Neighbourhood binomial test
# --------------------------------------------------------------------------

def _binom_pmf(k: int, n: int, p: float) -> float:
    p = min(max(p, 1e-9), 1.0 - 1e-9)
    return math.comb(n, k) * p**k * (1.0 - p) ** (n - k)


@dataclass(frozen=True, slots=True)
class NeighbourhoodResult:
    n: int
    k: int
    p_ambient: float
    p_background: float
    llr_db: float

    @property
    def verdict(self) -> str:
        return "adversarial" if self.llr_db > 0 else "environment-attributed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_neighbours": self.n,
            "k_anomalous": self.k,
            "p_ambient": round(self.p_ambient, 3),
            "p_background": round(self.p_background, 3),
            "llr_db": round(self.llr_db, 1),
            "verdict": "adversarial" if self.llr_db > 0 else "environment-attributed",
        }


def neighbourhood_test(
    k_anomalous: int,
    n_neighbours: int,
    *,
    p_ambient: float,
    p_background: float = 0.05,
) -> NeighbourhoodResult:
    """LLR in decibans for "isolated adversarial" vs "ambient denial".

        LLR = 10 * log10[ Binom(k; N, p_0) / Binom(k; N, p_amb) ]

    Positive => the suspect's anomaly is *not* shared by its neighbours =>
    adversarial. Negative => the whole neighbourhood is degrading together =>
    environment-attributed (exculpatory). Tech-doc worked example: N=15,
    p_amb=0.7, p_0=0.05 gives ~ -16 dB at k=14 and ~ +9 dB at k=1.
    """

    n = max(n_neighbours, 1)
    k = min(max(k_anomalous, 0), n)
    p_amb = min(max(p_ambient, 0.05), 0.98)
    num = _binom_pmf(k, n, p_background)
    den = _binom_pmf(k, n, p_amb)
    llr = 10.0 * math.log10(max(num, 1e-300) / max(den, 1e-300))
    # Clamp so one neighbourhood result cannot swamp the whole ledger. The
    # tech-doc worked examples (-16 dB, +9 dB) sit well inside this band; an
    # extreme binomial tail beyond it is not proportionally more informative
    # and just makes the report unreadable.
    llr = max(-20.0, min(15.0, llr))
    return NeighbourhoodResult(n, k, p_amb, p_background, llr)


# --------------------------------------------------------------------------
# Neighbourhood independence + anisotropy -- two guards the raw (k, n) count
# cannot see on its own.
# --------------------------------------------------------------------------

# Below this many flag-independent peers, the independence filter would be
# scoring on too few witnesses to mean anything -- fall back to the full set
# and say so, rather than report a confident number off 2 or 3 hulls.
_INDEPENDENCE_MIN_PEERS = 5
# Resultant length of the anomalous peers' bearing vectors, above which they
# read as clustered in one direction rather than spread around the compass.
# 0.6 corresponds to roughly a 90-100 degree spread, well inside "one shore
# jammer's shadow" and well outside "basin-wide ambient denial".
_ANISOTROPY_RESULTANT = 0.6
# Anisotropy is only checked once there are enough anomalous peers for a
# bearing spread to mean anything; below this a "cluster" is just noise.
_ANISOTROPY_MIN_ANOMALOUS = 4


@dataclass(frozen=True, slots=True)
class PeerObservation:
    """One nearby track, as seen for the neighbourhood test.

    ``same_flag`` is the closest thing AIS gives us for free to "same
    operator" -- the messages carry no operator field, but the MMSI's MID
    prefix decodes to a flag state (:func:`maritime_sa.identity.mmsi_flag`).
    It is a proxy, not a guarantee: a shared flag does not prove a shared
    fleet, and a different flag does not disprove one. It is still better
    than treating every hull in range as an independent witness.
    """

    mmsi: int
    anomalous: bool
    bearing_from_suspect_deg: float
    same_flag: bool


@dataclass(frozen=True, slots=True)
class NeighbourhoodAssessment:
    """A neighbourhood test, plus the two guards above.

    ``result`` is exactly :func:`neighbourhood_test` run on the peer set this
    assessment actually used -- the independence filter and radius may have
    already changed which peers those are; nothing downstream needs to
    re-derive ``k``/``n``.
    """

    result: NeighbourhoodResult
    n_peers_seen: int
    independence_ok: bool
    dropped_same_flag: int
    anisotropic: bool
    resultant_length: float | None
    # Set by the caller after the fact (see pipeline._neighbourhood_for): this
    # function only detects anisotropy, it does not itself go back for a wider
    # look -- that means re-querying the feed, which is the caller's job.
    radius_widened: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = self.result.to_dict()
        d.update(
            {
                "n_peers_seen": self.n_peers_seen,
                "independence_ok": self.independence_ok,
                "dropped_same_flag": self.dropped_same_flag,
                "anisotropic": self.anisotropic,
                "resultant_length": None if self.resultant_length is None else round(self.resultant_length, 3),
                "radius_widened": self.radius_widened,
            }
        )
        return d


def _resultant_length(bearings_deg: Sequence[float]) -> float:
    """Length in [0, 1] of the mean unit vector of a set of bearings.

    0 = bearings spread evenly around the compass (ambient). Close to 1 = all
    bearings point the same way (one directional source, e.g. a jammer).
    """

    if not bearings_deg:
        return 0.0
    rad = np.radians(np.asarray(bearings_deg, dtype=float))
    return float(math.hypot(np.mean(np.cos(rad)), np.mean(np.sin(rad))))


def neighbourhood_assessment(
    peers: Sequence[PeerObservation],
    *,
    p_ambient: float,
    p_background: float = 0.05,
    radius_widened: bool = False,
) -> NeighbourhoodAssessment:
    """Independence-filtered, anisotropy-aware wrapper around :func:`neighbourhood_test`.

    Two failure modes the plain binomial count cannot see:

    * **peer independence** -- if several of the "confirming" neighbours
      share the suspect's flag state, they may be one operator's fleet
      behaving alike rather than independent evidence that the environment
      is degrading everyone. Peers sharing the suspect's flag are dropped
      before counting, unless doing so would leave too few peers to say
      anything (:data:`_INDEPENDENCE_MIN_PEERS`), in which case the full set
      is used and ``independence_ok`` records the fallback.
    * **anisotropy** -- when the naive count is about to call a hull
      ISOLATED (few peers confirm the anomaly), a shore-based jammer can
      still be the true cause if those few confirming peers all sit in one
      bearing sector from the suspect rather than spreading around it: that
      clustering means a narrow-radius look may simply have missed the rest
      of the jammer's footprint. This function only reports the clustering
      (``anisotropic``); the caller decides whether to re-run at a wider
      radius before trusting an ISOLATED (incriminating) result -- widening
      is a data-gathering decision that belongs with whatever holds the
      feed, not with this pure function. A REGIONAL read is not re-checked
      this way: real regional denial sits along a coastline or basin edge,
      so anisotropy there is ordinary geography, not a jammer's signature.
    """

    independent = [p for p in peers if not p.same_flag]
    dropped = len(peers) - len(independent)

    # The filter's job is to drop correlated NOISE, not the only evidence
    # there is. If a real regional denial affects one flag state's traffic
    # more than others -- plausible in a basin with lane-level flag
    # segregation -- excluding "same flag as the suspect" throws away the
    # anomalous cohort itself and leaves only unaffected bystanders of other
    # flags, manufacturing a false ISOLATED reading out of ships that were
    # never in the affected zone. Trust the filtered set only if it still
    # retains at least half of the anomalous peers seen; otherwise the
    # exclusion is destroying signal, not correlated noise, and the full set
    # is used instead.
    total_anomalous = sum(1 for p in peers if p.anomalous)
    kept_anomalous = sum(1 for p in independent if p.anomalous)
    independence_ok = len(independent) >= _INDEPENDENCE_MIN_PEERS and (
        total_anomalous == 0 or kept_anomalous >= total_anomalous / 2.0
    )
    used = independent if independence_ok else list(peers)

    k = sum(1 for p in used if p.anomalous)
    n = len(used)
    result = neighbourhood_test(k, n, p_ambient=p_ambient, p_background=p_background)

    anomalous_bearings = [p.bearing_from_suspect_deg for p in used if p.anomalous]
    resultant = None
    anisotropic = False
    if len(anomalous_bearings) >= _ANISOTROPY_MIN_ANOMALOUS:
        resultant = _resultant_length(anomalous_bearings)
        anisotropic = resultant > _ANISOTROPY_RESULTANT

    return NeighbourhoodAssessment(
        result=result,
        n_peers_seen=len(peers),
        independence_ok=independence_ok,
        dropped_same_flag=dropped,
        anisotropic=anisotropic,
        resultant_length=resultant,
        radius_widened=radius_widened,
    )


# --------------------------------------------------------------------------
# Synthetic-track fingerprints (cheap, pure statistics, demo-safe)
# --------------------------------------------------------------------------

# Calibration guards. The three fingerprints below only mean anything for a
# vessel that is actually UNDERWAY and observed on a HIGH-RATE feed. Both
# thresholds were set against real Marine Cadastre traffic, not tuned: without
# them roughly a third of ordinary harbour traffic reads as spoofed, because
#
#   * a moored ship legitimately has near-zero jitter autocorrelation -- it is
#     not moving, so the residuals are receiver noise about a fixed point; and
#   * a decimated feed makes a clean straight autopilot leg look "too regular",
#     since the reported SOG/COG and the differenced SOG/COG agree to within
#     the rounding once you sample them a minute apart.
#
# Neither is spoofing. A guard that fails routes to "not applicable", never to
# "clean" -- an untestable hull is not an exonerated one.
UNDERWAY_MIN_SOG_KN = 2.0
UNDERWAY_MIN_DISPLACEMENT_M = 300.0
HIGH_RATE_MAX_MEDIAN_DT_S = 20.0


@dataclass(frozen=True, slots=True)
class FingerprintResult:
    lag1_autocorr: float | None
    lsb_chi2_p: float | None
    kinematic_residual: float | None
    verdict: str
    underway: bool = True
    high_rate: bool = True
    median_dt_s: float | None = None
    net_displacement_m: float | None = None
    median_sog_kn: float | None = None

    @property
    def applicable(self) -> bool:
        """Were the synthetic-motion tests meaningful for this track at all?"""

        return self.underway and self.high_rate

    @property
    def guard_detail(self) -> str:
        """Why the tests did not apply, phrased for the evidence card."""

        if self.applicable:
            return ""
        why = []
        if not self.underway:
            why.append(
                f"vessel not underway (median SOG {self.median_sog_kn or 0.0:.1f} kn, "
                f"moved {self.net_displacement_m or 0.0:.0f} m over the window)"
            )
        if not self.high_rate:
            why.append(f"feed decimated ({self.median_dt_s or 0.0:.0f} s between fixes)")
        return "; ".join(why)

    def to_dict(self) -> dict[str, Any]:
        return {
            "lag1_autocorr": None if self.lag1_autocorr is None else round(self.lag1_autocorr, 3),
            "lsb_chi2_p": None if self.lsb_chi2_p is None else round(self.lsb_chi2_p, 3),
            "kinematic_residual": None if self.kinematic_residual is None else round(self.kinematic_residual, 4),
            "verdict": self.verdict,
            "applicable": self.applicable,
            "underway": self.underway,
            "high_rate": self.high_rate,
            "median_dt_s": None if self.median_dt_s is None else round(self.median_dt_s, 1),
            "net_displacement_m": None if self.net_displacement_m is None else round(self.net_displacement_m, 1),
            "median_sog_kn": None if self.median_sog_kn is None else round(self.median_sog_kn, 2),
        }


def _detrended_residuals(vals: np.ndarray) -> np.ndarray:
    n = len(vals)
    x = np.arange(n, dtype=float)
    a, b = np.polyfit(x, vals, 1)
    return vals - (a * x + b)


def _lag1_autocorr(res: np.ndarray) -> float | None:
    if len(res) < 5 or np.allclose(res, 0.0):
        return 0.0 if len(res) >= 5 else None
    r0 = np.dot(res, res)
    if r0 == 0.0:
        return 0.0
    return float(np.dot(res[:-1], res[1:]) / r0)


def _lsb_uniformity_p(lats: np.ndarray, lons: np.ndarray) -> float | None:
    """Chi-square on the last significant digit of the 1/10000-minute grid."""

    if len(lats) < 12:
        return None
    units = np.concatenate([
        np.round(lats * 60.0 * 10000.0).astype(np.int64) % 10,
        np.round(lons * 60.0 * 10000.0).astype(np.int64) % 10,
    ])
    counts = np.bincount(units, minlength=10)[:10]
    expected = counts.sum() / 10.0
    if expected < 1.0:
        return None
    chi2 = float(np.sum((counts - expected) ** 2 / expected))
    # survival function of chi-square with 9 dof, via a regularised gamma
    return _chi2_sf(chi2, 9)


def _chi2_sf(x: float, k: int) -> float:
    """Upper tail of the chi-square CDF (small integer dof) without scipy."""

    if x <= 0:
        return 1.0
    # series for the regularised lower incomplete gamma P(k/2, x/2)
    a = k / 2.0
    xx = x / 2.0
    term = 1.0 / a
    total = term
    for i in range(1, 400):
        term *= xx / (a + i)
        total += term
        if term < 1e-12 * total:
            break
    p_lower = total * math.exp(-xx + a * math.log(xx) - math.lgamma(a))
    return max(0.0, min(1.0, 1.0 - p_lower))


def _track_regime(reps: Sequence[AisPositionReport]) -> tuple[float | None, float | None, float | None]:
    """(median dt between fixes, net displacement, median reported SOG)."""

    dts = [b.t - a.t for a, b in zip(reps, reps[1:]) if b.t > a.t]
    median_dt = float(np.median(dts)) if dts else None
    net_m = haversine_m(reps[0].pos, reps[-1].pos) if len(reps) >= 2 else None
    sogs = [r.sog_kn for r in reps if r.sog_kn is not None]
    median_sog = float(np.median(sogs)) if sogs else None
    return median_dt, net_m, median_sog


def _contiguous_run(reps: Sequence[AisPositionReport], *, gap_factor: float = 3.0) -> list[AisPositionReport]:
    """The longest stretch of fixes with no step much larger than the median.

    Comparing a first fix to a last fix across an AIS gap measures the gap, not
    the vessel. The gap classifier scores silences; this keeps the kinematic
    checks to the intervals actually observed.
    """

    reps = list(reps)
    if len(reps) < 3:
        return reps
    dts = [b.t - a.t for a, b in zip(reps, reps[1:]) if b.t > a.t]
    if not dts:
        return reps
    limit = max(float(np.median(dts)) * gap_factor, 60.0)

    best: list[AisPositionReport] = []
    current = [reps[0]]
    for a, b in zip(reps, reps[1:]):
        if b.t - a.t > limit:
            if len(current) > len(best):
                best = current
            current = [b]
        else:
            current.append(b)
    return current if len(current) > len(best) else best


def synthetic_fingerprints(reports: Sequence[AisPositionReport]) -> FingerprintResult:
    """Cheap statistical fingerprints of a generated track.

    Gated on the calibration guards above: on a moored hull or a decimated
    feed the tests are reported as not applicable rather than run, because
    there they fire on ordinary traffic.
    """

    reps = sorted(reports, key=lambda r: r.t)
    if len(reps) < 8:
        return FingerprintResult(None, None, None, "insufficient data")

    median_dt, net_m, median_sog = _track_regime(reps)
    underway = (
        (median_sog is not None and median_sog >= UNDERWAY_MIN_SOG_KN)
        and (net_m is not None and net_m >= UNDERWAY_MIN_DISPLACEMENT_M)
    )
    high_rate = median_dt is not None and median_dt <= HIGH_RATE_MAX_MEDIAN_DT_S
    guarded = FingerprintResult(
        None, None, None, "",
        underway=underway, high_rate=high_rate,
        median_dt_s=median_dt, net_displacement_m=net_m, median_sog_kn=median_sog,
    )
    if not guarded.applicable:
        # Not clean -- untestable. The distinction matters: a "no fingerprint"
        # here would let a moored spoofer collect an exoneration it never earned.
        return FingerprintResult(
            None, None, None,
            f"synthetic-motion tests not applicable: {guarded.guard_detail}",
            underway=underway, high_rate=high_rate,
            median_dt_s=median_dt, net_displacement_m=net_m, median_sog_kn=median_sog,
        )

    lats = np.array([r.lat for r in reps])
    lons = np.array([r.lon for r in reps])
    res_lat = _detrended_residuals(lats)
    res_lon = _detrended_residuals(lons)
    rho = None
    rho_lat = _lag1_autocorr(res_lat)
    rho_lon = _lag1_autocorr(res_lon)
    if rho_lat is not None and rho_lon is not None:
        rho = 0.5 * (rho_lat + rho_lon)

    lsb_p = _lsb_uniformity_p(lats, lons)

    # too-perfect kinematics: reported SOG/COG vs differenced SOG/COG
    resid = None
    diffs = []
    for a, b in zip(reps, reps[1:]):
        if a.sog_kn is None or b.t <= a.t:
            continue
        dist_nm = m_to_nm(haversine_m(a.pos, b.pos))
        dsog = dist_nm / ((b.t - a.t) / 3600.0)
        diffs.append(abs(dsog - (a.sog_kn or 0.0)))
    if diffs:
        resid = float(np.mean(diffs))

    flags = []
    if rho is not None and rho < 0.15:
        flags.append("white/near-zero jitter autocorrelation")
    if lsb_p is not None and lsb_p < 0.01:
        flags.append("LSB of position grid-quantised")
    if resid is not None and resid < 1e-3:
        flags.append("reported kinematics match differenced kinematics too exactly")
    verdict = "synthetic-track fingerprints present" if flags else "no synthetic-track fingerprint"
    if flags:
        verdict += ": " + "; ".join(flags)
    return FingerprintResult(
        rho, lsb_p, resid, verdict,
        underway=underway, high_rate=high_rate,
        median_dt_s=median_dt, net_displacement_m=net_m, median_sog_kn=median_sog,
    )


# --------------------------------------------------------------------------
# Bearing-rate test -- the range-free killer
# --------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class BearingRateResult:
    observed_rate_deg_s: float | None
    predicted_rate_sign: int | None      # -1, 0, +1 (needs no range)
    observed_rate_sign: int | None
    consistent: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "observed_rate_deg_s": None if self.observed_rate_deg_s is None else round(self.observed_rate_deg_s, 5),
            "predicted_rate_sign": self.predicted_rate_sign,
            "observed_rate_sign": self.observed_rate_sign,
            "consistent": self.consistent,
            "detail": self.detail,
        }


def bearing_rate_test(
    cam: Camera,
    eo_track: EoTrack,
    reported_pos: LatLon,
    reported_sog_kn: float | None,
    reported_cog_deg: float | None,
    *,
    centroid_px_noise: float = 2.0,
) -> BearingRateResult:
    """Compare observed bearing drift with what the reported state predicts.

    We do not have range ``r`` reliably, but the *sign and shape* carry the
    discrimination:

    * a frozen spoof predicts d(theta)/dt ~ 0 while we observe steady drift;
    * a fabricated velocity predicts a bearing-rate sign that the observation
      contradicts.
    """

    obs_rate = eo_track.bearing_rate_deg_s(cam)
    if obs_rate is None:
        return BearingRateResult(None, None, None, True, "insufficient EO track for a bearing rate")

    window_s = eo_track.detections[-1].t - eo_track.detections[0].t
    sigma = cam.bearing_rate_uncertainty_deg_s(centroid_px_noise, max(window_s, 1.0))
    obs_sign = 0 if abs(obs_rate) < 3.0 * sigma else int(math.copysign(1, obs_rate))

    if not reported_sog_kn or reported_cog_deg is None:
        return BearingRateResult(obs_rate, None, obs_sign, True, "no reported velocity to test against")

    brg_to_vessel = cam.bearing_of_column(eo_track.detections[-1].u_px)
    # dtheta_pred/dt proportional to SOG * sin(COG - theta); r>0 so only the
    # sign of sin(COG - theta) matters for the sign test.
    rel = angular_diff_deg(reported_cog_deg, brg_to_vessel)
    s = math.sin(math.radians(rel))
    if reported_sog_kn < 0.5:
        pred_sign = 0
    elif abs(s) < 0.09:
        pred_sign = 0
    else:
        pred_sign = int(math.copysign(1, s))

    if pred_sign == 0 and obs_sign != 0:
        return BearingRateResult(
            obs_rate, pred_sign, obs_sign, False,
            f"reported state predicts ~stationary bearing; camera sees drift {obs_rate:+.4f} deg/s",
        )
    if obs_sign == 0 and pred_sign != 0 and abs(reported_sog_kn) > 3.0:
        return BearingRateResult(
            obs_rate, pred_sign, obs_sign, False,
            "reported velocity predicts bearing drift; camera sees a static bearing",
        )
    if pred_sign != 0 and obs_sign != 0 and pred_sign != obs_sign:
        return BearingRateResult(
            obs_rate, pred_sign, obs_sign, False,
            "observed bearing-rate sign is opposite to the reported velocity's prediction",
        )
    return BearingRateResult(obs_rate, pred_sign, obs_sign, True, "observed bearing rate is consistent with some plausible range")


# --------------------------------------------------------------------------
# Assembly
# --------------------------------------------------------------------------

@dataclass(slots=True)
class GnssAssessment:
    contact_id: str
    terms: list[LedgerTerm]
    neighbourhood: NeighbourhoodResult | None = None
    fingerprints: FingerprintResult | None = None
    bearing_rate: BearingRateResult | None = None
    interference: InterferenceSample | None = None
    # Hypotheses that were tested and did not survive -- in both directions:
    # innocent explanations the evidence ruled out, and accusations the
    # evidence ruled out. Carries the figure that killed each one.
    rejected: list[RejectedHypothesis] = field(default_factory=list)
    # Tests that could not be run at all. Distinct from a rejection: an
    # untestable hull is not an exonerated one.
    limits: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "contact_id": self.contact_id,
            "terms": [t.to_dict() for t in self.terms],
            "considered_and_rejected": [r.to_dict() for r in self.rejected],
            "limits": self.limits,
            "neighbourhood": None if self.neighbourhood is None else self.neighbourhood.to_dict(),
            "fingerprints": None if self.fingerprints is None else self.fingerprints.to_dict(),
            "bearing_rate": None if self.bearing_rate is None else self.bearing_rate.to_dict(),
            "interference": None if self.interference is None else self.interference.to_dict(),
        }


def _term(cls: AnomalyClass, key: str, name: str, delta_db: float, **prov: Any) -> LedgerTerm:
    incriminating = delta_db > 0
    return LedgerTerm(
        name=name,
        delta_db=delta_db,
        kind=TermKind.INCRIMINATING if incriminating else TermKind.EXCULPATORY,
        provenance={"anomaly_class": cls.value, **prov},
        jam_immune=is_jam_immune(cls),
        requires_interference=(not incriminating) and JAMMING_CAN_CAUSE[cls],
        key=key,
    )


def assess_gnss(
    *,
    contact_id: str,
    reports: Sequence[AisPositionReport],
    declared_loa_m: float | None = None,
    observed_loa_m: float | None = None,
    imo: int | str | None = None,
    duplicate_mmsi_positions: list[tuple[LatLon, float]] | None = None,
    duplicate_identity_positions: list[tuple[LatLon, float]] | None = None,  # same IMO/name, different MMSI
    identity_history: list[tuple[str, str, str]] | None = None,   # (name, flag, callsign) over time
    neighbourhood_k: int | None = None,
    neighbourhood_n: int | None = None,
    neighbourhood_independence_ok: bool = True,
    neighbourhood_anisotropic: bool = False,
    neighbourhood_radius_widened: bool = False,
    interference: InterferenceSample | None = None,
    cam: Camera | None = None,
    eo_track: EoTrack | None = None,
) -> GnssAssessment:
    """Run every available GNSS test and return ledger terms + diagnostics."""

    reps = sorted(reports, key=lambda r: r.t)
    terms: list[LedgerTerm] = []
    rejected: list[RejectedHypothesis] = []
    limits: list[str] = []

    # --- offline identity (jam-immune) -------------------------------
    latest_mmsi = reps[-1].mmsi if reps else None
    if latest_mmsi is not None:
        findings = check_identity(latest_mmsi, imo)
        if findings and all(f.ok for f in findings):
            rejected.append(
                RejectedHypothesis(
                    "the broadcast identity is structurally forged",
                    "every offline identity check passed: "
                    + ", ".join(f"{f.field} ok" for f in findings),
                    {"checks": [f.field for f in findings]},
                )
            )
        for f in findings:
            if not f.ok:
                cls = AnomalyClass.INVALID_IDENTITY
                terms.append(_term(cls, "INVALID_IDENTITY_FIELD",
                                   f"invalid {f.field}: {f.detail}", W("INVALID_IDENTITY_FIELD"),
                                   field=f.field))

    # --- duplicate MMSI (jam-immune) -------------------------------
    if duplicate_mmsi_positions is not None and not duplicate_mmsi_positions and reps:
        rejected.append(
            RejectedHypothesis(
                "this MMSI is being broadcast by a second hull",
                "no other transmitter on this MMSI was heard in the window",
                {"candidates_checked": 0},
            )
        )
    if duplicate_mmsi_positions and reps:
        ref_pos, ref_t = reps[-1].pos, reps[-1].t
        for pos, t in duplicate_mmsi_positions:
            sep_nm = m_to_nm(haversine_m(ref_pos, pos))
            dt = abs(t - ref_t)
            if sep_nm > 5.0 and dt < 15 * 60:
                terms.append(
                    _term(
                        AnomalyClass.DUPLICATE_MMSI,
                        "DUPLICATE_MMSI_SIMULTANEOUS",
                        f"same MMSI broadcasting {sep_nm:.0f} nm apart within {dt / 60:.0f} min",
                        W("DUPLICATE_MMSI_SIMULTANEOUS"),
                        separation_nm=round(sep_nm, 1),
                        dt_s=round(dt, 1),
                    )
                )
                break

    # --- duplicate identity: same IMO/name, different MMSI (jam-immune) --
    if duplicate_identity_positions and reps:
        ref_pos, ref_t = reps[-1].pos, reps[-1].t
        for pos, t in duplicate_identity_positions:
            sep_nm = m_to_nm(haversine_m(ref_pos, pos))
            dt = abs(t - ref_t)
            if sep_nm > 5.0 and dt < 30 * 60:
                terms.append(
                    _term(
                        AnomalyClass.DUPLICATE_MMSI,
                        "DUPLICATE_IDENTITY_SECOND_MMSI",
                        f"declared identity broadcast by a second MMSI {sep_nm:.0f} nm away within {dt / 60:.0f} min",
                        W("DUPLICATE_IDENTITY_SECOND_MMSI"),
                        separation_nm=round(sep_nm, 1),
                        dt_s=round(dt, 1),
                    )
                )
                break

    # --- identity churn (jam-immune) -----------------------------
    if identity_history and len({tuple(x) for x in identity_history}) >= 3:
        terms.append(
            _term(
                AnomalyClass.IDENTITY_CHURN,
                "IDENTITY_CHURN_HIGH",
                f"name/flag/callsign changed {len({tuple(x) for x in identity_history})} times",
                W("IDENTITY_CHURN_HIGH"),
                distinct_identities=len({tuple(x) for x in identity_history}),
            )
        )

    # --- dimension mismatch (jam-immune) -----------------------
    if declared_loa_m and observed_loa_m and declared_loa_m > 0:
        ratio = observed_loa_m / declared_loa_m
        if ratio > 2.0 or ratio < 0.5:
            db = min(
                W_scale("DIMENSION_CONTRADICTION", "cap"),
                W_scale("DIMENSION_CONTRADICTION", "base")
                + W_scale("DIMENSION_CONTRADICTION", "per_octave") * abs(math.log2(ratio)),
            )
            terms.append(
                _term(
                    AnomalyClass.DIMENSION_MISMATCH,
                    "DIMENSION_CONTRADICTION",
                    f"declared LOA {declared_loa_m:.0f} m vs observed hull ~{observed_loa_m:.0f} m",
                    round(db, 1),
                    declared_loa_m=declared_loa_m,
                    observed_loa_m=observed_loa_m,
                )
            )

    # --- self-consistency: reported motion vs observed motion ------
    #
    # Checked BEFORE the fingerprint guards, and deliberately outside them.
    # A hull reporting 12 kn from a position that has not moved is the
    # strongest thing in this function that needs no camera, and it is
    # exactly the track the calibration guards refuse to fingerprint --
    # "not underway" by displacement while claiming to be underway by SOG is
    # not an untestable hull, it is a contradiction. Letting the guard
    # swallow it would trade a false positive on moored traffic for a false
    # negative on the frozen spoof.
    #
    # Two constraints keep it off ordinary traffic, both learned the same way
    # the fingerprint guards were:
    #
    #   * the REPORTED speed must itself be underway. A vessel swinging at
    #     anchor reports a few tenths of a knot, and integrating that over a
    #     long window "implies" hundreds of metres it was never going to
    #     travel. Anchored is not frozen.
    #   * the window must be contiguous. Measuring first-to-last across a
    #     50-hour AIS gap is measuring the gap, which the gap classifier
    #     already scores.
    run = _contiguous_run(reps)
    if len(run) >= 8:
        window_s = run[-1].t - run[0].t
        _dt, net_m, med_sog = _track_regime(run)
        if window_s > 0 and net_m is not None and med_sog is not None and med_sog >= UNDERWAY_MIN_SOG_KN:
            implied_m = med_sog * 1852.0 / 3600.0 * window_s
            if implied_m >= 500.0 and net_m < 0.1 * implied_m:
                terms.append(
                    _term(
                        AnomalyClass.FROZEN_POSITION,
                        "REPORTED_MOTION_FROZEN",
                        f"reports {med_sog:.1f} kn for {window_s / 60:.0f} min but has moved "
                        f"{net_m:.0f} m (implied {implied_m / 1852.0:.1f} nm)",
                        W("REPORTED_MOTION_FROZEN"),
                        reported_sog_kn=round(med_sog, 2),
                        implied_m=round(implied_m, 1),
                        observed_m=round(net_m, 1),
                        window_s=round(window_s, 1),
                    )
                )

    # --- synthetic-track fingerprints -----------------------
    fp = synthetic_fingerprints(reps)
    if not fp.applicable:
        # P4: the guards suppress the tests, they do not clear the hull.
        limits.append(f"synthetic-track fingerprints not evaluated -- {fp.guard_detail}")
    elif fp.verdict.startswith("no synthetic-track fingerprint"):
        rejected.append(
            RejectedHypothesis(
                "the track was machine-generated (spoofed rather than jammed)",
                f"jitter autocorrelation {fp.lag1_autocorr:.2f} (>=0.15 is natural), "
                f"LSB chi-square p={fp.lsb_chi2_p if fp.lsb_chi2_p is None else round(fp.lsb_chi2_p, 3)}, "
                f"kinematic residual {fp.kinematic_residual if fp.kinematic_residual is None else round(fp.kinematic_residual, 4)} kn"
                if fp.lag1_autocorr is not None
                else fp.verdict,
                fp.to_dict(),
            )
        )
    if fp.lag1_autocorr is not None and fp.lag1_autocorr < 0.15:
        terms.append(_term(AnomalyClass.POSITION_JUMP, "SUB_NOISE_JITTER",
                           "lag-1 jitter autocorrelation ~0 (simulator-like)", W("SUB_NOISE_JITTER"),
                           lag1_autocorr=round(fp.lag1_autocorr, 3)))
    if fp.lsb_chi2_p is not None and fp.lsb_chi2_p < 0.01:
        terms.append(_term(AnomalyClass.POSITION_JUMP, "GRID_QUANTIZATION",
                           "position LSB grid-quantised (chi-square reject)", W("GRID_QUANTIZATION"),
                           lsb_chi2_p=round(fp.lsb_chi2_p, 4)))
    if fp.kinematic_residual is not None and fp.kinematic_residual < 1e-3:
        terms.append(_term(AnomalyClass.VELOCITY_CONTRADICTED, "CONSTANT_DELTA",
                           "reported vs differenced kinematics match too exactly", W("CONSTANT_DELTA"),
                           kinematic_residual=round(fp.kinematic_residual, 5)))

    # --- self-confessed GNSS trouble (exculpatory, jamming-caused) --
    if reps:
        last = reps[-1]
        if confesses_gnss_trouble(last.utc_second, last.position_accuracy):
            terms.append(
                _term(
                    AnomalyClass.DEGRADED_ACCURACY,
                    "SELF_REPORTED_EPFS_TROUBLE",
                    f"transponder reports EPFS trouble (UTC-second {last.utc_second}, pos-acc {last.position_accuracy})",
                    W("SELF_REPORTED_EPFS_TROUBLE"),
                    utc_second=last.utc_second,
                    position_accuracy=last.position_accuracy,
                )
            )

    # --- bearing-rate test -------------------------------------
    br = None
    if cam is not None and eo_track is not None and reps:
        last = reps[-1]
        br = bearing_rate_test(cam, eo_track, last.pos, last.sog_kn, last.cog_deg)
        if br.consistent and br.observed_rate_deg_s is not None and br.predicted_rate_sign is not None:
            rejected.append(
                RejectedHypothesis(
                    "the reported velocity is fabricated",
                    f"camera bearing rate {br.observed_rate_deg_s:+.4f} deg/s agrees in sign with "
                    f"the reported course and speed",
                    br.to_dict(),
                )
            )
        elif br.observed_rate_deg_s is None:
            limits.append(f"camera bearing-rate cross-check not evaluated -- {br.detail}")
        if not br.consistent:
            terms.append(
                _term(
                    AnomalyClass.VELOCITY_CONTRADICTED,
                    "CAMERA_CONTRADICTION",
                    f"bearing-rate test failed: {br.detail}",
                    W("CAMERA_CONTRADICTION"),
                    observed_rate_deg_s=br.observed_rate_deg_s,
                )
            )

    # --- neighbourhood test ----------------------------------
    nb = None
    if neighbourhood_k is not None and neighbourhood_n is not None:
        p_amb = interference.mean if interference is not None else 0.6
        nb = neighbourhood_test(neighbourhood_k, neighbourhood_n, p_ambient=max(p_amb, 0.3))
        cls = AnomalyClass.FROZEN_POSITION  # jamming-caused class
        guard_note = ""
        if not neighbourhood_independence_ok:
            guard_note += " (too few flag-independent peers -- fell back to the full, unfiltered set)"
        if neighbourhood_radius_widened:
            guard_note += " (anomalous peers were directionally clustered -- re-checked at 2x radius)"
        rejected.append(
            RejectedHypothesis(
                "ambient GNSS denial explains this position"
                if nb.llr_db >= 0
                else "this hull is an isolated spoofer",
                f"{nb.k} of {nb.n} independent nearby tracks degraded "
                f"(binomial LLR {nb.llr_db:+.1f} dB against p_ambient={nb.p_ambient:.2f}){guard_note}",
                {**nb.to_dict(), "independence_ok": neighbourhood_independence_ok,
                 "anisotropic": neighbourhood_anisotropic, "radius_widened": neighbourhood_radius_widened},
            )
        )
        nb_prov = {**nb.to_dict(), "independence_ok": neighbourhood_independence_ok,
                   "anisotropic": neighbourhood_anisotropic, "radius_widened": neighbourhood_radius_widened}
        if nb.llr_db >= 0:
            terms.append(
                _term(cls, "NEIGHBOURHOOD_ISOLATED",
                      f"neighbourhood: only {nb.k}/{nb.n} nearby tracks degraded (isolated){guard_note}",
                      round(nb.llr_db, 1), **nb_prov)
            )
        else:
            terms.append(
                _term(cls, "NEIGHBOURHOOD_REGIONAL",
                      f"neighbourhood: {nb.k}/{nb.n} nearby tracks degrading together (ambient denial){guard_note}",
                      round(nb.llr_db, 1), **nb_prov)
            )

    # --- ambient field annotation ---------------------------
    if interference is None:
        limits.append("no ambient GNSS interference estimate available for this cell")
    else:
        if interference.unknown:
            limits.append(
                "ambient GNSS interference state is unknown here (estimator variance too high); "
                "this is not a report of a clean cell"
            )
            terms.append(
                LedgerTerm(
                    "ambient GNSS interference state here is unknown (high estimator variance)",
                    0.0,
                    TermKind.OBSERVATION,
                    {"interference": interference.to_dict()},
                    key="INTERFERENCE_STATE_UNKNOWN",
                )
            )
        elif interference.present:
            terms.append(
                _term(
                    AnomalyClass.DEGRADED_ACCURACY,
                    "REGIONAL_INTERFERENCE_ACTIVE",
                    f"regional GNSS interference active (mean {interference.mean:.2f}), ADS-B corroborated",
                    W("REGIONAL_INTERFERENCE_ACTIVE"),
                    **interference.to_dict(),
                )
            )

    if nb is None:
        limits.append("neighbourhood correlation test not run -- no peer set supplied")

    return GnssAssessment(
        contact_id=contact_id,
        terms=terms,
        neighbourhood=nb,
        fingerprints=fp,
        bearing_rate=br,
        interference=interference,
        rejected=rejected,
        limits=limits,
    )
