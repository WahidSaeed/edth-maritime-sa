"""Position Implausibility Score (§6.2).

PIS answers "is something wrong with this position?" — NOT whose fault it is.
Fault attribution is character.py (§6.3) + neighborhood.py (§6.4). Keep separate.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ..config import thresholds
from ..geo import angular_diff_deg, dead_reckon, haversine_m
from ..models import Fix
from ..tracks.kinematics import max_speed_kn, required_speed_kn


@dataclass(frozen=True)
class PIS:
    score: float
    score_a_kinematic: float
    score_b_land: float
    score_c_self_consistency: float
    score_d_contradiction: float
    n_fixes: int
    computed_from: dict = field(default_factory=dict)

    @property
    def elevated(self) -> bool:
        return self.score > thresholds().pis.elevated


def _score_a(fixes, ship_type, margin) -> tuple[float, int]:
    infeasible = n = 0
    for a, b in zip(fixes, fixes[1:]):
        rs = required_speed_kn(a, b)
        if rs is None:
            continue
        n += 1
        if rs > max_speed_kn(ship_type) * margin:
            infeasible += 1
    return (infeasible / n if n else 0.0), n


def _score_b(fixes, on_land) -> float:
    if on_land is None:
        return 0.0
    return sum(1 for f in fixes if on_land(f.lonlat)) / len(fixes) if fixes else 0.0


def _score_c(fixes, norm_m) -> float:
    res = []
    for a, b in zip(fixes, fixes[1:]):
        if a.sog_kn is None or a.cog_deg is None:
            continue
        dt = (b.t - a.t).total_seconds()
        if dt <= 0:
            continue
        res.append(haversine_m(dead_reckon(a.lonlat, a.sog_kn, a.cog_deg, dt), b.lonlat))
    if not res:
        return 0.0
    res.sort()
    return min(1.0, res[len(res) // 2] / norm_m)


def _score_d(fixes, angle_deg, min_sog) -> float:
    contra = n = 0
    for f in fixes:
        if f.cog_deg is None or f.heading_deg is None or f.sog_kn is None:
            continue
        n += 1
        if (abs(angular_diff_deg(f.cog_deg, f.heading_deg)) > angle_deg
                and f.sog_kn > min_sog and abs(f.rot or 0.0) < 5.0):
            contra += 1
    return contra / n if n else 0.0


def implausibility(fixes: list[Fix], ship_type: int | None = None,
                   on_land: Callable | None = None) -> PIS:
    t = thresholds().pis
    w = t.weights
    a, n_tr = _score_a(fixes, ship_type, t.max_speed_margin)
    b = _score_b(fixes, on_land)
    c = _score_c(fixes, t.self_consistency_norm_m)
    d = _score_d(fixes, t.contradiction_angle_deg, t.contradiction_min_sog_kn)
    score = w["kinematic"] * a + w["land"] * b + w["self_consistency"] * c + w["contradiction"] * d
    return PIS(round(score, 4), round(a, 4), round(b, 4), round(c, 4), round(d, 4), len(fixes),
              {"weights": {k: w[k] for k in ("kinematic", "land", "self_consistency", "contradiction")},
               "n_transitions": n_tr, "ship_type": ship_type, "max_speed_kn": max_speed_kn(ship_type)})
