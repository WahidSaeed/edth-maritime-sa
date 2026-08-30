"""Bearing-gate association (§7.2).

Hard rule: >1 AIS candidate in the gate -> DO NOT associate. An ambiguous
association that produces a confident verdict is the worst failure mode — you
would accuse the wrong ship. Require association_conf > 0.8 before any term.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..config import thresholds
from ..geo import angular_diff_deg, initial_bearing_deg
from .geometry import CameraSite


@dataclass(frozen=True)
class Candidate:
    mmsi: int
    position: tuple[float, float]


@dataclass(frozen=True)
class Association:
    mmsi: int | None
    association_conf: float
    n_in_gate: int
    reason: str


def associate(cam: CameraSite, observed_bearing_deg: float, observed_sigma_deg: float,
              candidates: list[Candidate]) -> Association:
    gate = thresholds().vision.bearing_gate_sigma * max(observed_sigma_deg, cam.sigma_calib_deg)
    in_gate = [(c, abs(angular_diff_deg(initial_bearing_deg(cam.lonlat, c.position), observed_bearing_deg)))
               for c in candidates]
    in_gate = [(c, d) for c, d in in_gate if d <= gate]
    if not in_gate:
        return Association(None, 0.0, 0, "no AIS candidate in bearing gate — contact of interest")
    if len(in_gate) > 1:
        return Association(None, 0.0, len(in_gate), "multiple AIS candidates in gate — will not associate (§7.2)")
    c, dd = in_gate[0]
    conf = max(0.0, 1.0 - dd / gate)
    ok = conf > thresholds().vision.association_conf_min
    return Association(c.mmsi, round(conf, 3), 1,
                       "single unambiguous candidate" if ok else "candidate too far from gate centre")
