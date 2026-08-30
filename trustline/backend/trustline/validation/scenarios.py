"""Synthetic golden windows (§2.5.6, §16). Geometry and statistics are real;
the AIS is simulated and the camera photons are not — disclosed at
/about/provenance. Each scenario returns (window_id, list[VesselInput], at).
Deterministic.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

from ..integrity.discriminator import CameraFinding
from ..models import AisMessage, VesselStatic
from ..pipeline import VesselInput

T0 = datetime(2026, 7, 19, 20, 0, 0, tzinfo=timezone.utc)
_M_PER_DEG_LAT = 111_320.0


def _leg(mmsi, lon0, lat0, cog, sog_kn, *, n=60, step_s=15, sigma_m=6.0, seed=0,
         quantize_k=None, sentinels=False, t0=T0):
    rnd = random.Random(seed)
    mlon = _M_PER_DEG_LAT * math.cos(math.radians(lat0))
    v = sog_kn * 1852.0 / 3600.0
    out = []
    for i in range(n):
        dt = i * step_s
        dx = v * dt * math.sin(math.radians(cog)) + rnd.gauss(0, sigma_m)
        dy = v * dt * math.cos(math.radians(cog)) + rnd.gauss(0, sigma_m)
        lon = lon0 + dx / mlon
        lat = lat0 + dy / _M_PER_DEG_LAT
        if quantize_k is not None:
            q = 10 ** quantize_k
            lon, lat = round(lon * q) / q, round(lat * q) / q
        out.append(AisMessage(
            received_at=t0 + timedelta(seconds=dt), mmsi=mmsi, msg_type=1, lon=lon, lat=lat,
            sog_kn=102.3 if sentinels else sog_kn, cog_deg=cog, heading_deg=int(cog), rot=0.0,
            nav_status=0, position_accuracy=False if sentinels else True,
            source=f"replay:{mmsi}", msg_id=f"ais_message:{mmsi}:{i}"))
    return out


def _static(mmsi, ship_type=70, imo=9074729):
    return VesselStatic(mmsi=mmsi, imo=imo, name=f"VESSEL {mmsi}", ship_type=ship_type,
                        dim_bow=100, dim_stern=100)


def scenario_regional_degradation():
    """Scene 2 -> ENV_DEGRADED. Subject implausible, but 14/31 peers equally
    degraded and character reads natural."""
    vessels = [VesselInput(273100001, _leg(273100001, 31.00, 46.10, 100, 11, sigma_m=340.0, seed=1,
                                           sentinels=True), _static(273100001), "op-A", 273)]
    for k in range(13):
        m = 273100100 + k
        vessels.append(VesselInput(m, _leg(m, 31.0 + 0.03 * math.cos(k), 46.05 + 0.03 * math.sin(k),
                                           90 + k, 10 + k % 4, sigma_m=320.0, seed=100 + k, sentinels=True),
                                   _static(m), f"op-{k}", 200 + k))
    for k in range(17):
        m = 273100300 + k
        vessels.append(VesselInput(m, _leg(m, 31.1 + 0.01 * k, 46.2 - 0.01 * k, 80, 12, sigma_m=6.0,
                                           seed=300 + k), _static(m), f"cl-{k}", 300 + k))
    return "BS-2026-07-19-regional", vessels, T0 + timedelta(minutes=13)


def scenario_fabricated_track():
    """Scene 3 -> POSITION_FABRICATED. One hull: peers clean, interference low,
    sub-noise jitter + camera bearing-rate contradiction."""
    subj = 273200001
    vessels = [VesselInput(subj, _leg(subj, 31.20, 46.00, 90, 14, sigma_m=0.35, seed=5),
                           _static(subj), "op-X", 273,
                           camera=CameraFinding(True, 6.3, "CAMERA_CONTRADICTION",
                                                ("visual_detection:441", "visual_track:88")))]
    for k in range(20):
        m = 273200100 + k
        vessels.append(VesselInput(m, _leg(m, 31.25 + 0.02 * math.cos(k), 46.05 + 0.02 * math.sin(k),
                                           85 + k, 11 + k % 3, sigma_m=6.0, seed=500 + k),
                                   _static(m), f"n-{k}", 400 + k))
    return "BS-2026-07-19-fabricated", vessels, T0 + timedelta(minutes=13)


def scenario_benign_quiet():
    """A benign window — the correct output is silence (§11)."""
    vessels = []
    for k in range(25):
        m = 273300000 + k
        vessels.append(VesselInput(m, _leg(m, 31.0 + 0.01 * k, 46.0 + 0.01 * k, 80 + k, 12, sigma_m=6.0,
                                           seed=700 + k), _static(m), f"q-{k}", 500 + k,
                                   prior_clean_history_30d=True))
    return "BS-2026-05-quiet-window", vessels, T0 + timedelta(minutes=13)


def scenario_contradiction():
    """Scene 4 -> ABSTAIN. Regional interference active but subject reads synthetic."""
    _, vessels, at = scenario_regional_degradation()
    vessels[0] = VesselInput(273100001, _leg(273100001, 31.00, 46.10, 100, 11, sigma_m=0.3, seed=1),
                             _static(273100001), "op-A", 273)
    return "BS-2026-07-19-contradiction", vessels, at


ALL = {
    "regional": scenario_regional_degradation,
    "fabricated": scenario_fabricated_track,
    "benign": scenario_benign_quiet,
    "contradiction": scenario_contradiction,
}
