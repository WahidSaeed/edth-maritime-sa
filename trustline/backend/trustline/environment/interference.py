"""GNSS interference layer (§6.1).

Two sources feed interference_cell: gpsjam.org (ADS-B derived, independent of
maritime data) and AIS-derived degradation markers (secondary, not independent,
weighted lower — never alone drives ENV_DEGRADED).

P4: NEVER return index 0.0 for missing data. Missing != clear. confidence=0
routes the caller to ABSTAIN.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..config import thresholds
from ..models import InterferenceState

_CELL_DEG = 0.2   # stand-in for h3 res 5 until h3-py is wired


def cell_key(point: tuple[float, float]) -> str:
    lon, lat = point
    return f"{math.floor(lon / _CELL_DEG) * _CELL_DEG:.1f}:{math.floor(lat / _CELL_DEG) * _CELL_DEG:.1f}"


@dataclass
class _Sample:
    index: float
    source: str
    window_start: datetime
    sample_count: int


class InterferenceLayer:
    def __init__(self) -> None:
        self._cells: dict[str, list[_Sample]] = {}

    def ingest(self, point, at: datetime, index: float, source: str, sample_count: int = 1) -> None:
        self._cells.setdefault(cell_key(point), []).append(
            _Sample(max(0.0, min(1.0, index)), source, at, sample_count))

    def interference_at(self, point, at: datetime) -> InterferenceState:
        win = timedelta(minutes=thresholds().interference.window_min * 4)
        key = cell_key(point)
        samples = [s for s in self._cells.get(key, [])
                   if abs((s.window_start - at).total_seconds()) <= win.total_seconds()]
        if not samples:
            return InterferenceState(0.0, (), 0.0, key)
        num = den = 0.0
        for s in samples:
            age = abs((s.window_start - at).total_seconds())
            # AIS-derived is not independent (§2.5.2) -> weight it lower
            src_w = 0.5 if s.source == "derived_ais" else 1.0
            w = src_w * s.sample_count * math.exp(-age / win.total_seconds())
            num += w * s.index
            den += w
        idx = num / den if den else 0.0
        srcs = tuple(sorted({s.source for s in samples}))
        conf = min(1.0, 0.4 * len(srcs) + 0.1 * min(len(samples), 6))
        # AIS-derived alone must not carry high confidence
        if srcs == ("derived_ais",):
            conf = min(conf, 0.5)
        return InterferenceState(round(idx, 4), srcs, round(conf, 3), key)


def derived_ais_index(fixes) -> float:
    """Fraction of fixes showing GNSS-degradation markers (source='derived_ais')."""
    if not fixes:
        return 0.0
    bad = sum(1 for f in fixes if (
        f.position_accuracy is False or abs(f.lat) > 89.9 or abs(f.lon) > 179.9
        or (f.sog_kn is not None and abs(f.sog_kn - 102.3) < 0.1)))
    return bad / len(fixes)
