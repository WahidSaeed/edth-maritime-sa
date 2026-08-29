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
from dataclasses import dataclass
from enum import Enum
from typing import Any, Sequence

import numpy as np

from .ais import AisPositionReport, confesses_gnss_trouble
from .eo import Camera, EoTrack
from .geodesy import LatLon, angular_diff_deg, haversine_m, m_to_nm
from .identity import check_identity
from .interference import InterferenceSample
from .ledger import LedgerTerm, TermKind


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
# Synthetic-track fingerprints (cheap, pure statistics, demo-safe)
# --------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class FingerprintResult:
    lag1_autocorr: float | None
    lsb_chi2_p: float | None
    kinematic_residual: float | None
    verdict: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "lag1_autocorr": None if self.lag1_autocorr is None else round(self.lag1_autocorr, 3),
            "lsb_chi2_p": None if self.lsb_chi2_p is None else round(self.lsb_chi2_p, 3),
            "kinematic_residual": None if self.kinematic_residual is None else round(self.kinematic_residual, 4),
            "verdict": self.verdict,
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


def synthetic_fingerprints(reports: Sequence[AisPositionReport]) -> FingerprintResult:
    reps = sorted(reports, key=lambda r: r.t)
    if len(reps) < 8:
        return FingerprintResult(None, None, None, "insufficient data")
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
    return FingerprintResult(rho, lsb_p, resid, verdict)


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

    def to_dict(self) -> dict[str, Any]:
        return {
            "contact_id": self.contact_id,
            "terms": [t.to_dict() for t in self.terms],
            "neighbourhood": None if self.neighbourhood is None else self.neighbourhood.to_dict(),
            "fingerprints": None if self.fingerprints is None else self.fingerprints.to_dict(),
            "bearing_rate": None if self.bearing_rate is None else self.bearing_rate.to_dict(),
            "interference": None if self.interference is None else self.interference.to_dict(),
        }


def _term(cls: AnomalyClass, name: str, delta_db: float, **prov: Any) -> LedgerTerm:
    incriminating = delta_db > 0
    return LedgerTerm(
        name=name,
        delta_db=delta_db,
        kind=TermKind.INCRIMINATING if incriminating else TermKind.EXCULPATORY,
        provenance={"anomaly_class": cls.value, **prov},
        jam_immune=is_jam_immune(cls),
        requires_interference=(not incriminating) and JAMMING_CAN_CAUSE[cls],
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
    interference: InterferenceSample | None = None,
    cam: Camera | None = None,
    eo_track: EoTrack | None = None,
) -> GnssAssessment:
    """Run every available GNSS test and return ledger terms + diagnostics."""

    reps = sorted(reports, key=lambda r: r.t)
    terms: list[LedgerTerm] = []

    # --- offline identity (jam-immune) -------------------------------
    latest_mmsi = reps[-1].mmsi if reps else None
    if latest_mmsi is not None:
        for f in check_identity(latest_mmsi, imo):
            if not f.ok:
                cls = AnomalyClass.INVALID_IDENTITY
                terms.append(_term(cls, f"invalid {f.field}: {f.detail}", 15.0, field=f.field))

    # --- duplicate MMSI (jam-immune) -------------------------------
    if duplicate_mmsi_positions and reps:
        ref_pos, ref_t = reps[-1].pos, reps[-1].t
        for pos, t in duplicate_mmsi_positions:
            sep_nm = m_to_nm(haversine_m(ref_pos, pos))
            dt = abs(t - ref_t)
            if sep_nm > 5.0 and dt < 15 * 60:
                terms.append(
                    _term(
                        AnomalyClass.DUPLICATE_MMSI,
                        f"same MMSI broadcasting {sep_nm:.0f} nm apart within {dt / 60:.0f} min",
                        18.0,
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
                        f"declared identity broadcast by a second MMSI {sep_nm:.0f} nm away within {dt / 60:.0f} min",
                        16.0,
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
                f"name/flag/callsign changed {len({tuple(x) for x in identity_history})} times",
                9.0,
                distinct_identities=len({tuple(x) for x in identity_history}),
            )
        )

    # --- dimension mismatch (jam-immune) -----------------------
    if declared_loa_m and observed_loa_m and declared_loa_m > 0:
        ratio = observed_loa_m / declared_loa_m
        if ratio > 2.0 or ratio < 0.5:
            db = min(16.0, 6.0 + 8.0 * abs(math.log2(ratio)))
            terms.append(
                _term(
                    AnomalyClass.DIMENSION_MISMATCH,
                    f"declared LOA {declared_loa_m:.0f} m vs observed hull ~{observed_loa_m:.0f} m",
                    round(db, 1),
                    declared_loa_m=declared_loa_m,
                    observed_loa_m=observed_loa_m,
                )
            )

    # --- synthetic-track fingerprints -----------------------
    fp = synthetic_fingerprints(reps)
    if fp.lag1_autocorr is not None and fp.lag1_autocorr < 0.15:
        terms.append(_term(AnomalyClass.POSITION_JUMP, "lag-1 jitter autocorrelation ~0 (simulator-like)", 6.0,
                           lag1_autocorr=round(fp.lag1_autocorr, 3)))
    if fp.lsb_chi2_p is not None and fp.lsb_chi2_p < 0.01:
        terms.append(_term(AnomalyClass.POSITION_JUMP, "position LSB grid-quantised (chi-square reject)", 5.0,
                           lsb_chi2_p=round(fp.lsb_chi2_p, 4)))
    if fp.kinematic_residual is not None and fp.kinematic_residual < 1e-3:
        terms.append(_term(AnomalyClass.VELOCITY_CONTRADICTED, "reported vs differenced kinematics match too exactly", 6.0,
                           kinematic_residual=round(fp.kinematic_residual, 5)))

    # --- self-confessed GNSS trouble (exculpatory, jamming-caused) --
    if reps:
        last = reps[-1]
        if confesses_gnss_trouble(last.utc_second, last.position_accuracy):
            terms.append(
                _term(
                    AnomalyClass.DEGRADED_ACCURACY,
                    f"transponder reports EPFS trouble (UTC-second {last.utc_second}, pos-acc {last.position_accuracy})",
                    -5.0,
                    utc_second=last.utc_second,
                    position_accuracy=last.position_accuracy,
                )
            )

    # --- bearing-rate test -------------------------------------
    br = None
    if cam is not None and eo_track is not None and reps:
        last = reps[-1]
        br = bearing_rate_test(cam, eo_track, last.pos, last.sog_kn, last.cog_deg)
        if not br.consistent:
            terms.append(
                _term(
                    AnomalyClass.VELOCITY_CONTRADICTED,
                    f"bearing-rate test failed: {br.detail}",
                    12.0,
                    observed_rate_deg_s=br.observed_rate_deg_s,
                )
            )

    # --- neighbourhood test ----------------------------------
    nb = None
    if neighbourhood_k is not None and neighbourhood_n is not None:
        p_amb = interference.mean if interference is not None else 0.6
        nb = neighbourhood_test(neighbourhood_k, neighbourhood_n, p_ambient=max(p_amb, 0.3))
        cls = AnomalyClass.FROZEN_POSITION  # jamming-caused class
        if nb.llr_db >= 0:
            terms.append(
                _term(cls, f"neighbourhood: only {nb.k}/{nb.n} nearby tracks degraded (isolated)", round(nb.llr_db, 1),
                      **nb.to_dict())
            )
        else:
            terms.append(
                _term(cls, f"neighbourhood: {nb.k}/{nb.n} nearby tracks degrading together (ambient denial)",
                      round(nb.llr_db, 1), **nb.to_dict())
            )

    # --- ambient field annotation ---------------------------
    if interference is not None:
        if interference.unknown:
            terms.append(
                LedgerTerm(
                    "ambient GNSS interference state here is unknown (high estimator variance)",
                    0.0,
                    TermKind.OBSERVATION,
                    {"interference": interference.to_dict()},
                )
            )
        elif interference.present:
            terms.append(
                _term(
                    AnomalyClass.DEGRADED_ACCURACY,
                    f"regional GNSS interference active (mean {interference.mean:.2f}), ADS-B corroborated",
                    -7.0,
                    **interference.to_dict(),
                )
            )

    return GnssAssessment(
        contact_id=contact_id,
        terms=terms,
        neighbourhood=nb,
        fingerprints=fp,
        bearing_rate=br,
        interference=interference,
    )
