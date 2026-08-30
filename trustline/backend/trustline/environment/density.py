"""Local vessel density / VHF slot pressure (§5.2 T2)."""
from __future__ import annotations

from datetime import datetime, timedelta

from ..geo import haversine_m


def local_density(positions: dict[int, tuple[float, float]], center: tuple[float, float],
                  radius_nm: float) -> int:
    r_m = radius_nm * 1852.0
    return sum(1 for p in positions.values() if haversine_m(center, p) <= r_m)


def co_silent_count(last_seen: dict[int, datetime], cell_of, center_cell, at: datetime,
                    window_min: float = 10.0) -> int:
    lo, hi = at - timedelta(minutes=window_min), at + timedelta(minutes=window_min)
    return sum(1 for mmsi, t in last_seen.items()
               if lo <= t <= hi and cell_of(mmsi) == center_cell)
