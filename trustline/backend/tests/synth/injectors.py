"""Synthetic spoof injector (§12). Take a clean recorded track, inject each
C1..C6 signature. Also the demo generator."""
from __future__ import annotations

import math
import random
from datetime import timedelta

from trustline.models import Fix

_M_PER_DEG_LAT = 111_320.0


def clean_track(n=40, *, start_lon=31.0, start_lat=46.0, sog_kn=12.0, cog_deg=90.0,
                step_s=10, sigma_m=5.0, seed=1, start_t=None):
    from tests.conftest import T0

    start_t = start_t or T0
    rnd = random.Random(seed)
    mlon = _M_PER_DEG_LAT * math.cos(math.radians(start_lat))
    v_ms = sog_kn * 1852.0 / 3600.0
    out = []
    for i in range(n):
        dt = i * step_s
        dx = v_ms * dt * math.sin(math.radians(cog_deg)) + rnd.gauss(0, sigma_m)
        dy = v_ms * dt * math.cos(math.radians(cog_deg)) + rnd.gauss(0, sigma_m)
        out.append(Fix(t=start_t + timedelta(seconds=dt),
                       lon=start_lon + dx / mlon, lat=start_lat + dy / _M_PER_DEG_LAT,
                       sog_kn=sog_kn, cog_deg=cog_deg, heading_deg=cog_deg, rot=0.0,
                       nav_status=0, position_accuracy=True, msg_id=f"ais_message:{i}"))
    return out


def inject_sub_noise_jitter(track):
    return clean_track(len(track), sigma_m=0.3, seed=2, start_lon=track[0].lon, start_lat=track[0].lat)


def inject_grid_quantization(track, k=3):
    q = 10 ** k
    return [Fix(**{**f.__dict__, "lon": round(f.lon * q) / q, "lat": round(f.lat * q) / q}) for f in track]


def inject_frozen_position(track):
    p = track[0]
    return [Fix(**{**f.__dict__, "lon": p.lon, "lat": p.lat, "sog_kn": 10.0}) for f in track]


def inject_teleport_with_coherence(track):
    half = len(track) // 2
    a = clean_track(half, sigma_m=0.5, seed=3, start_lon=31.0, start_lat=46.0)
    b = clean_track(len(track) - half, sigma_m=0.5, seed=4, start_lon=31.6, start_lat=46.0,
                    start_t=a[-1].t + timedelta(seconds=10))
    return a + b


def inject_natural_jamming(track):
    noisy = clean_track(len(track), sigma_m=45.0, seed=7, start_lon=track[0].lon, start_lat=track[0].lat)
    return [Fix(**{**f.__dict__, "position_accuracy": False, "sog_kn": 102.3}) for f in noisy]
