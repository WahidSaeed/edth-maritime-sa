"""The camera cross-check (§7.3).

A radio message can lie about position; it cannot lie about the angle at which
light arrives at a lens. Compare observed bearing RATE against the AIS-predicted
bearing rate. A significant, sustained mismatch proves fabricated velocity — at
any range where the vessel is resolvable, no range estimate needed.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..config import thresholds
from ..geo import dead_reckon, initial_bearing_deg
from ..models import Fix
from .geometry import CameraSite


@dataclass(frozen=True)
class BearingSample:
    t_s: float
    bearing_deg: float
    sigma_deg: float


@dataclass(frozen=True)
class CrossCheckResult:
    fired: bool
    z: float
    dtheta_obs_rate: float
    dtheta_pred_rate: float
    residual_rate: float
    sigma_rate: float
    dwell_s: float
    association_conf: float
    visibility: float
    reason: str
    computed_from: dict = field(default_factory=dict)


def _linfit_rate(t: np.ndarray, y_deg: np.ndarray) -> tuple[float, float]:
    y = np.degrees(np.unwrap(np.radians(y_deg)))
    A = np.vstack([t, np.ones_like(t)]).T
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    n = len(t)
    if n > 2:
        resid = y - A @ coef
        s2 = float(resid @ resid) / (n - 2)
        se = float(np.sqrt(s2 / max(np.sum((t - t.mean()) ** 2), 1e-9)))
    else:
        se = float("inf")
    return float(coef[0]), se


def cross_check(cam: CameraSite, observed: list[BearingSample], ais_window: list[Fix], *,
                association_conf: float, visibility: float) -> CrossCheckResult:
    t = thresholds().vision
    if len(observed) < 3 or len(ais_window) < 2:
        return CrossCheckResult(False, 0, 0, 0, 0, 0, 0, association_conf, visibility,
                                "insufficient samples", {})
    ot = np.array([s.t_s for s in observed])
    obs_rate, obs_se = _linfit_rate(ot, np.array([s.bearing_deg for s in observed]))
    base = ais_window[0]
    pred = [initial_bearing_deg(cam.lonlat, dead_reckon(base.lonlat, base.sog_kn or 0.0,
                                                        base.cog_deg or 0.0, s.t_s)) for s in observed]
    pred_rate, pred_se = _linfit_rate(ot, np.array(pred))
    residual = obs_rate - pred_rate
    sigma_obs = max(obs_se, float(np.mean([s.sigma_deg for s in observed])) / max(ot[-1] - ot[0], 1e-6))
    sigma_r = float(np.sqrt(sigma_obs ** 2 + pred_se ** 2))
    z = residual / sigma_r if sigma_r > 0 else 0.0
    dwell = float(ot[-1] - ot[0])
    fired = (abs(z) > t.z_threshold and dwell >= t.min_dwell_s
             and association_conf > t.association_conf_min and visibility >= t.min_visibility)
    reason = "CAMERA_CONTRADICTION" if fired else _why_not(
        abs(z) > t.z_threshold, dwell >= t.min_dwell_s,
        association_conf > t.association_conf_min, visibility >= t.min_visibility)
    return CrossCheckResult(fired, round(z, 3), round(obs_rate, 6), round(pred_rate, 6),
                            round(residual, 6), round(sigma_r, 6), round(dwell, 1),
                            association_conf, visibility, reason,
                            {"z": round(z, 3), "obs_rate_deg_s": round(obs_rate, 5),
                             "pred_rate_deg_s": round(pred_rate, 5), "dwell_s": round(dwell, 1),
                             "z_threshold": t.z_threshold, "min_dwell_s": t.min_dwell_s})


def _why_not(z_ok, dwell_ok, assoc_ok, vis_ok) -> str:
    if not assoc_ok:
        return "association confidence below 0.8 — will not accuse"
    if not vis_ok:
        return "frame visibility below threshold"
    if not dwell_ok:
        return "contradiction not sustained long enough"
    if not z_ok:
        return "bearing rate consistent with broadcast course"
    return "no contradiction"
