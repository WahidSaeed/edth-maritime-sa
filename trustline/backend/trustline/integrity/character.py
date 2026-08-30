"""Character classifier — noisy (jamming) vs synthetic (spoofing) (§6.3).

Jamming degrades; spoofing substitutes. Different signatures.
character_score in [-1, +1]: -1 strongly natural/jamming, +1 strongly synthetic.

Calibration guards (learned against real Marine-Cadastre data): the synthetic-
motion tests (C1/C2/C3/C5) only mean something for a vessel that is actually
UNDERWAY and observed on a HIGH-RATE feed. A moored ship legitimately has
near-zero jitter; a decimated (>=1/min) feed makes a clean straight autopilot
leg look "suspiciously regular". Neither is spoofing.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..config import thresholds
from ..enums import CharacterClass
from ..geo import haversine_m
from ..models import Fix

_M_PER_DEG_LAT = 111_320.0


@dataclass(frozen=True)
class CharacterResult:
    character_score: float
    klass: CharacterClass
    signatures: tuple[str, ...]
    natural_markers: tuple[str, ...]
    residual_sigma_m: float
    computed_from: dict = field(default_factory=dict)


def character(fixes: list[Fix], *, baseline_sigma_m: float | None = None,
              infeasible_jump_present: bool = False) -> CharacterResult:
    t = thresholds().character
    sigs: list[str] = []
    nat: list[str] = []
    d: dict = {}

    sigma = _cv_residual_sigma(fixes)
    d["residual_sigma_m"] = None if math.isnan(sigma) else round(sigma, 3)

    cadence = _median_dt_s(fixes)
    disp = _displacement_m(fixes)
    med_sog = _median_sog(fixes)
    underway = (med_sog is None or med_sog >= t.underway_min_sog_kn) and disp >= t.underway_min_displacement_m
    hirate = cadence is not None and cadence <= t.high_rate_max_dt_s
    d.update(cadence_s=cadence, displacement_m=round(disp, 1), median_sog_kn=med_sog,
             underway=underway, high_rate_feed=hirate)

    # C1 SUB-NOISE JITTER
    if underway and not math.isnan(sigma) and sigma < t.sub_noise_sigma_m:
        sigs.append("SUB_NOISE_JITTER")

    # C2 GRID QUANTIZATION — needs the raw high-rate feed
    chi2_p = _grid_quantization_pvalue(fixes) if hirate else None
    d["grid_quantization_p"] = chi2_p
    if chi2_p is not None and chi2_p < 0.001:
        sigs.append("GRID_QUANTIZATION")

    # C3 CONSTANT-DELTA — high-rate + underway
    cv = _constant_delta_cv(fixes) if (hirate and underway) else None
    d["constant_delta_cv"] = cv
    if cv is not None and cv < t.constant_delta_cv and len(fixes) >= t.constant_delta_min_fixes:
        sigs.append("CONSTANT_DELTA")

    # C4 TELEPORT-WITH-COHERENCE — clean segment, infeasible jump, clean segment
    if infeasible_jump_present:
        seg = _segment_sigmas_around_largest_jump(fixes)
        d["teleport_segment_sigmas_m"] = [round(s, 2) for s in seg]
        if seg and all(s < t.gps_noise_floor_m for s in seg):
            sigs.append("TELEPORT_WITH_COHERENCE")

    # C5 CIRCLE / RING SIGNATURE
    circ = _circle_fit(fixes) if underway else None
    d["circle"] = circ
    if circ and circ["r2"] > t.circle_r2:
        lo, hi = t.circle_radius_nm
        if lo <= circ["radius_nm"] <= hi:
            sigs.append("CIRCLE_SIGNATURE")

    # C6 FROZEN POSITION, ADVANCING TIME
    if _frozen_position(fixes, t.frozen_min_fixes, t.frozen_min_sog_kn, t.frozen_max_move_m):
        sigs.append("FROZEN_POSITION")

    # C7 NATURAL-NOISE MARKERS (exculpatory)
    if _natural_markers(fixes, sigma):
        nat.append("NATURAL_NOISE_SIGNATURE")

    score = _score(sigs, nat, sigma)
    if score >= 0.34:
        klass = CharacterClass.SYNTHETIC
    elif score <= -0.34:
        klass = CharacterClass.NATURAL
    else:
        klass = CharacterClass.NEUTRAL

    return CharacterResult(round(score, 3), klass, tuple(sigs), tuple(nat),
                           d["residual_sigma_m"] if d["residual_sigma_m"] is not None else float("nan"), d)


_SIG_WEIGHT = {"SUB_NOISE_JITTER": 0.35, "GRID_QUANTIZATION": 0.3, "CONSTANT_DELTA": 0.25,
               "TELEPORT_WITH_COHERENCE": 0.6, "CIRCLE_SIGNATURE": 0.5, "FROZEN_POSITION": 0.5}


def _score(sigs, nat, sigma) -> float:
    s = sum(_SIG_WEIGHT.get(k, 0.2) for k in sigs)
    if "NATURAL_NOISE_SIGNATURE" in nat:
        s -= 0.6
    if not math.isnan(sigma) and sigma > 3 * thresholds().character.gps_noise_floor_m:
        s -= 0.3
    return max(-1.0, min(1.0, s))


def _local_xy(fixes) -> np.ndarray:
    lat0 = fixes[0].lat
    mlon = _M_PER_DEG_LAT * math.cos(math.radians(lat0))
    return np.array([[(f.lon - fixes[0].lon) * mlon, (f.lat - fixes[0].lat) * _M_PER_DEG_LAT]
                     for f in fixes])


def _cv_residual_sigma(fixes) -> float:
    if len(fixes) < 3:
        return float("nan")
    xy = _local_xy(fixes)
    ts = np.array([(f.t - fixes[0].t).total_seconds() for f in fixes])
    A = np.vstack([ts, np.ones_like(ts)]).T
    res_sq = np.zeros(len(fixes))
    for col in (0, 1):
        coef, *_ = np.linalg.lstsq(A, xy[:, col], rcond=None)
        res_sq += (xy[:, col] - A @ coef) ** 2
    return float(np.sqrt(np.mean(res_sq)))


def _median_dt_s(fixes) -> float | None:
    if len(fixes) < 2:
        return None
    dts = sorted((b.t - a.t).total_seconds() for a, b in zip(fixes, fixes[1:]))
    return dts[len(dts) // 2]


def _displacement_m(fixes) -> float:
    if len(fixes) < 2:
        return 0.0
    xs = [f.lon for f in fixes]
    ys = [f.lat for f in fixes]
    return max(haversine_m((min(xs), min(ys)), (max(xs), min(ys))),
               haversine_m((min(xs), min(ys)), (min(xs), max(ys))))


def _median_sog(fixes) -> float | None:
    v = sorted(f.sog_kn for f in fixes if f.sog_kn is not None)
    return v[len(v) // 2] if v else None


def _segment_sigmas_around_largest_jump(fixes) -> list[float]:
    if len(fixes) < 6:
        return []
    dists = [haversine_m(a.lonlat, b.lonlat) for a, b in zip(fixes, fixes[1:])]
    split = int(np.argmax(dists)) + 1
    left, right = fixes[:split], fixes[split:]
    if len(left) < 3 or len(right) < 3:
        return []
    return [_cv_residual_sigma(left), _cv_residual_sigma(right)]


def _constant_delta_cv(fixes) -> float | None:
    if len(fixes) < 3:
        return None
    dlat = np.array([b.lat - a.lat for a, b in zip(fixes, fixes[1:])])
    m = np.mean(np.abs(dlat))
    return 0.0 if m == 0 else float(np.std(dlat) / m)


def _grid_quantization_pvalue(fixes) -> float | None:
    if len(fixes) < 8:
        return None
    best = 1.0
    for k in (3, 4, 5, 6):
        digits = []
        for f in fixes:
            for v in (f.lon, f.lat):
                digits.append(int(round(abs(v) * (10 ** k))) % 10)
        counts = np.bincount(np.array(digits), minlength=10)[:10]
        exp = counts.sum() / 10.0
        if exp < 1:
            continue
        chi2 = float(np.sum((counts - exp) ** 2 / exp))
        best = min(best, math.exp(-max(0.0, chi2 - 9) / 6.0))
    return round(best, 6)


def _circle_fit(fixes) -> dict | None:
    if len(fixes) < 6:
        return None
    xy = _local_xy(fixes)
    x, y = xy[:, 0], xy[:, 1]
    A = np.vstack([x, y, np.ones_like(x)]).T
    sol, *_ = np.linalg.lstsq(A, x ** 2 + y ** 2, rcond=None)
    cx, cy = sol[0] / 2.0, sol[1] / 2.0
    r = math.sqrt(max(0.0, sol[2] + cx ** 2 + cy ** 2))
    if r <= 0:
        return None
    rad = np.sqrt((x - cx) ** 2 + (y - cy) ** 2)
    ss_res = float(np.sum((rad - r) ** 2))
    ss_tot = float(np.sum((rad - np.mean(rad)) ** 2)) or 1e-9
    return {"r2": round(1 - ss_res / ss_tot, 4), "radius_nm": round(r / 1852.0, 3)}


def _frozen_position(fixes, min_fixes, min_sog, max_move_m) -> bool:
    run = 1
    for a, b in zip(fixes, fixes[1:]):
        if (b.sog_kn or 0.0) > min_sog and haversine_m(a.lonlat, b.lonlat) < max_move_m:
            run += 1
            if run >= min_fixes:
                return True
        else:
            run = 1
    return False


def _natural_markers(fixes, sigma) -> bool:
    sentinel = any((abs(f.lat) > 89.9 or abs(f.lon) > 179.9
                    or (f.sog_kn is not None and abs(f.sog_kn - 102.3) < 0.1)) for f in fixes)
    pa_low = any(f.position_accuracy is False for f in fixes)
    elevated = (not math.isnan(sigma)) and sigma > thresholds().character.gps_noise_floor_m
    return (sentinel or pa_low) and elevated
