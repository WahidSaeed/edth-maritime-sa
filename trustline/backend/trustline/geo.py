"""Pure geodesy. No I/O, no state, deterministic (P5). Points are (lon, lat)."""
from __future__ import annotations

import math

EARTH_R_M = 6_371_000.0
NM_M = 1852.0


def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon1, lat1 = math.radians(a[0]), math.radians(a[1])
    lon2, lat2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_R_M * math.asin(min(1.0, math.sqrt(h)))


def initial_bearing_deg(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon1, lat1 = math.radians(a[0]), math.radians(a[1])
    lon2, lat2 = math.radians(b[0]), math.radians(b[1])
    dlon = lon2 - lon1
    y = math.sin(dlon) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def destination(origin: tuple[float, float], bearing_deg: float, dist_m: float) -> tuple[float, float]:
    br = math.radians(bearing_deg)
    lon1, lat1 = math.radians(origin[0]), math.radians(origin[1])
    dr = dist_m / EARTH_R_M
    lat2 = math.asin(math.sin(lat1) * math.cos(dr) + math.cos(lat1) * math.sin(dr) * math.cos(br))
    lon2 = lon1 + math.atan2(
        math.sin(br) * math.sin(dr) * math.cos(lat1),
        math.cos(dr) - math.sin(lat1) * math.sin(lat2),
    )
    return (math.degrees(lon2), math.degrees(lat2))


def dead_reckon(origin: tuple[float, float], sog_kn: float, cog_deg: float, dt_s: float) -> tuple[float, float]:
    return destination(origin, cog_deg, sog_kn * NM_M / 3600.0 * dt_s)


def angular_diff_deg(a: float, b: float) -> float:
    d = (a - b + 180.0) % 360.0 - 180.0
    return d + 360.0 if d <= -180.0 else d


def normalize360(deg: float) -> float:
    return deg % 360.0


def point_in_ring(pt: tuple[float, float], ring: list) -> bool:
    """Ray-cast point-in-polygon. ring is [[lon,lat],...]."""
    x, y = pt
    inside = False
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < xin:
                inside = not inside
    return inside


def dist_to_polyline_m(pt: tuple[float, float], line: list) -> float:
    """Approx min distance from pt to a polyline [[lon,lat],...] in metres."""
    best = float("inf")
    for a, b in zip(line, line[1:]):
        best = min(best, _seg_dist_m(pt, tuple(a), tuple(b)))
    if not line[1:]:
        best = haversine_m(pt, tuple(line[0]))
    return best


def _seg_dist_m(p, a, b) -> float:
    # local equirectangular around p
    latm = math.radians((a[1] + b[1]) / 2)
    kx = math.cos(latm)
    px, py = 0.0, 0.0
    ax, ay = (a[0] - p[0]) * kx, (a[1] - p[1])
    bx, by = (b[0] - p[0]) * kx, (b[1] - p[1])
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        t = 0.0
    else:
        t = max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
    cx, cy = ax + t * dx, ay + t * dy
    deg = math.hypot(cx - px, cy - py)
    return math.radians(deg) * EARTH_R_M
