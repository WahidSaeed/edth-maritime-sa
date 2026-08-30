"""Receiver coverage model (§5.3).

Built offline from >=72h of recorded AIS. For each h3 res-7 cell:
  msg_per_vessel_hour = total_messages / (unique_mmsi * hours_observed)
normalized to p_reception against the 90th-percentile cell. Cells with
sample_hours < 2 -> p_reception = None -> routes to ABSTAIN, not UNEXPLAINED.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

from ..config import thresholds

_CELL_DEG = 0.05   # ~res-7 stand-in


def cov_cell(point) -> str:
    lon, lat = point
    return f"{math.floor(lon / _CELL_DEG) * _CELL_DEG:.2f}:{math.floor(lat / _CELL_DEG) * _CELL_DEG:.2f}"


@dataclass
class CoverageModel:
    p_reception: dict[str, float | None]

    def at(self, point) -> float | None:
        return self.p_reception.get(cov_cell(point))

    @classmethod
    def build(cls, messages, hours_observed: float) -> "CoverageModel":
        by_cell_msgs: dict[str, int] = defaultdict(int)
        by_cell_mmsi: dict[str, set] = defaultdict(set)
        for m in messages:
            if not m.has_position:
                continue
            c = cov_cell(m.lonlat)
            by_cell_msgs[c] += 1
            by_cell_mmsi[c].add(m.mmsi)
        rate: dict[str, float] = {}
        for c, n in by_cell_msgs.items():
            v = len(by_cell_mmsi[c]) or 1
            rate[c] = n / (v * max(hours_observed, 1e-6))
        if not rate:
            return cls({})
        vals = sorted(rate.values())
        p90 = vals[int(0.9 * (len(vals) - 1))] or 1.0
        min_hours = thresholds().coverage.min_sample_hours
        out: dict[str, float | None] = {}
        for c, r in rate.items():
            out[c] = None if hours_observed < min_hours else min(1.0, r / p90)
        return cls(out)
