"""Synthetic camera (§7.6). Given a known AIS track and a placed virtual camera,
render the ground-truth bearing series and add calibrated noise. The geometry
and the statistics are real; the photons are not (disclosed at /about/provenance).
"""
from __future__ import annotations

import random

from ..geo import initial_bearing_deg
from ..models import Fix
from .bearing_rate import BearingSample
from .geometry import CameraSite


def render_bearing_series(cam: CameraSite, track: list[Fix], *, sigma_deg: float = 0.4,
                          seed: int = 0, fabricate_rate_deg_s: float | None = None) -> list[BearingSample]:
    """One BearingSample per fix. If fabricate_rate_deg_s is set, the *observed*
    bearing follows a different rate than the AIS track implies — the injected
    fabricated-velocity case."""
    rnd = random.Random(seed)
    t0 = track[0].t
    out: list[BearingSample] = []
    base_bearing = initial_bearing_deg(cam.lonlat, track[0].lonlat)
    for f in track:
        ts = (f.t - t0).total_seconds()
        if fabricate_rate_deg_s is None:
            b = initial_bearing_deg(cam.lonlat, f.lonlat)
        else:
            b = base_bearing + fabricate_rate_deg_s * ts
        out.append(BearingSample(ts, (b + rnd.gauss(0, sigma_deg)) % 360.0, sigma_deg))
    return out
