"""SOG/COG/ROT derivation and kinematic achievability. Pure functions."""
from __future__ import annotations

from ..geo import haversine_m
from ..models import Fix

_MAX_SPEED_BY_TYPE: dict[tuple[int, int], float] = {
    (30, 39): 18.0,   # fishing / tug / special
    (40, 49): 45.0,   # high-speed craft
    (60, 69): 28.0,   # passenger
    (70, 79): 26.0,   # cargo
    (80, 89): 18.0,   # tanker
}
_DEFAULT_MAX_SPEED_KN = 30.0


def max_speed_kn(ship_type: int | None) -> float:
    if ship_type is None:
        return _DEFAULT_MAX_SPEED_KN
    for (lo, hi), v in _MAX_SPEED_BY_TYPE.items():
        if lo <= ship_type <= hi:
            return v
    return _DEFAULT_MAX_SPEED_KN


def required_speed_kn(a: Fix, b: Fix) -> float | None:
    dt = (b.t - a.t).total_seconds()
    if dt <= 0:
        return None
    return haversine_m(a.lonlat, b.lonlat) / dt * 3600.0 / 1852.0


def is_infeasible(a: Fix, b: Fix, ship_type: int | None, margin: float) -> bool:
    rs = required_speed_kn(a, b)
    return rs is not None and rs > max_speed_kn(ship_type) * margin


def implied_speed_kn(p0: tuple[float, float], p1: tuple[float, float], dt_s: float) -> float | None:
    if dt_s <= 0:
        return None
    return haversine_m(p0, p1) / dt_s * 3600.0 / 1852.0
