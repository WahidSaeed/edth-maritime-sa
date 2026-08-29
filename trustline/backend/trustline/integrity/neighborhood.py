"""Neighborhood correlation — the single most important test (§6.4).

Is a bad position the environment's fault or the hull's? Ask the neighbours.
Many independent peers equally degraded -> REGIONAL (exculpatory).
This hull alone + low interference -> ISOLATED (inculpatory).

Two mandatory guards:
  * peer-set independence: drop peers correlated with the subject (operator, flag)
    or the test self-confirms.
  * directional check: a shore jammer produces an anisotropic affected-peer
    cloud; a lone hull can sit inside a narrow lobe. Widen R before ISOLATED.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..config import thresholds
from ..enums import NeighborhoodClass
from ..geo import haversine_m, initial_bearing_deg


@dataclass(frozen=True)
class Peer:
    mmsi: int
    position: tuple[float, float]
    pis: float
    n_fixes: int
    operator_key: str | None = None
    flag: int | None = None


@dataclass(frozen=True)
class NeighborhoodResult:
    klass: NeighborhoodClass
    affected_fraction: float
    n_peers: int
    radius_nm: float
    interference_index: float
    anisotropic: bool
    independence_ok: bool
    computed_from: dict = field(default_factory=dict)


def neighborhood_verdict(center, subject_operator_key, subject_flag, peers: list[Peer],
                         interference_index: float, *, radius_nm: float | None = None) -> NeighborhoodResult:
    t = thresholds().neighborhood
    R = radius_nm if radius_nm is not None else t.radius_nm

    in_range = [p for p in peers
                if haversine_m(center, p.position) / 1852.0 <= R and p.n_fixes >= t.min_fixes_per_peer]
    independent = [p for p in in_range
                   if not (subject_operator_key and p.operator_key == subject_operator_key)
                   and not (subject_flag not in (None, 0) and p.flag == subject_flag)]
    independence_ok = len(independent) >= t.min_peers
    used = independent if independent else in_range

    if len(used) < t.min_peers:
        return NeighborhoodResult(NeighborhoodClass.INSUFFICIENT_PEERS, 0.0, len(used), R,
                                  interference_index, False, independence_ok,
                                  {"in_range": len(in_range), "independent": len(independent),
                                   "min_peers": t.min_peers})

    affected = [p for p in used if p.pis > thresholds().pis.elevated]
    frac = len(affected) / len(used)
    aniso = _is_anisotropic(center, affected, t.anisotropy_resultant)
    cf = {"affected": len(affected), "peers": len(used), "affected_fraction": round(frac, 4),
          "interference_index": interference_index, "regional_frac": t.regional_frac,
          "isolated_frac": t.isolated_frac, "anisotropic": aniso, "radius_nm": R}

    if frac >= t.regional_frac:
        klass = NeighborhoodClass.REGIONAL
    elif frac <= t.isolated_frac and interference_index < t.isolated_max_interference:
        if aniso and radius_nm is None:
            return neighborhood_verdict(center, subject_operator_key, subject_flag, peers,
                                        interference_index, radius_nm=R * 2.0)
        klass = NeighborhoodClass.ISOLATED
    else:
        klass = NeighborhoodClass.AMBIGUOUS

    return NeighborhoodResult(klass, round(frac, 4), len(used), R, interference_index,
                              aniso, independence_ok, cf)


def _is_anisotropic(center, affected, threshold: float) -> bool:
    if len(affected) < 4:
        return False
    b = np.radians([initial_bearing_deg(center, p.position) for p in affected])
    r = math.hypot(float(np.mean(np.cos(b))), float(np.mean(np.sin(b))))
    return r > threshold
