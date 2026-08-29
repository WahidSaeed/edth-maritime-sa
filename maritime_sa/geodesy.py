"""Small self-contained geodesy helpers.

The build plan warns against a heavyweight GIS stack on the field box
(single on-premises machine, tolerant of power cuts). shapely/geopandas are
convenient but not required for the geometry this tool actually does:
great-circle range and bearing, cross-track distance from the declared
corridor polyline, and point-in-polygon for geofences. Those are cheap to
write directly against a spherical earth, which is accurate to a few tenths
of a percent over the tens of nautical miles that matter in the Odesa
approaches.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

EARTH_RADIUS_M = 6_371_008.8
_NM_IN_M = 1852.0


def nm_to_m(nm: float) -> float:
    return nm * _NM_IN_M


def m_to_nm(m: float) -> float:
    return m / _NM_IN_M


@dataclass(frozen=True, slots=True)
class LatLon:
    """A WGS84-ish position in decimal degrees."""

    lat: float
    lon: float

    def __post_init__(self) -> None:
        if not -90.0 <= self.lat <= 90.0:
            raise ValueError(f"latitude out of range: {self.lat}")
        if not -180.0 <= self.lon <= 180.0:
            raise ValueError(f"longitude out of range: {self.lon}")

    def as_tuple(self) -> tuple[float, float]:
        return (self.lat, self.lon)


def haversine_m(a: LatLon, b: LatLon) -> float:
    """Great-circle distance in metres."""

    lat1, lon1, lat2, lon2 = map(math.radians, (a.lat, a.lon, b.lat, b.lon))
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def initial_bearing_deg(a: LatLon, b: LatLon) -> float:
    """Forward azimuth from ``a`` to ``b`` in degrees true, 0..360."""

    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlon = math.radians(b.lon - a.lon)
    x = math.sin(dlon) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def destination(a: LatLon, bearing_deg: float, distance_m: float) -> LatLon:
    """Position reached from ``a`` on ``bearing_deg`` after ``distance_m``."""

    ang = distance_m / EARTH_RADIUS_M
    brg = math.radians(bearing_deg)
    lat1, lon1 = math.radians(a.lat), math.radians(a.lon)
    lat2 = math.asin(math.sin(lat1) * math.cos(ang) + math.cos(lat1) * math.sin(ang) * math.cos(brg))
    lon2 = lon1 + math.atan2(
        math.sin(brg) * math.sin(ang) * math.cos(lat1),
        math.cos(ang) - math.sin(lat1) * math.sin(lat2),
    )
    lon2 = (math.degrees(lon2) + 540.0) % 360.0 - 180.0
    return LatLon(math.degrees(lat2), lon2)


def angular_diff_deg(a: float, b: float) -> float:
    """Smallest signed difference ``a - b`` wrapped to (-180, 180]."""

    return (a - b + 180.0) % 360.0 - 180.0


def cross_track_distance_m(p: LatLon, seg_a: LatLon, seg_b: LatLon) -> float:
    """Signed distance of ``p`` from the great-circle through the segment.

    Positive is to the right of the ``seg_a -> seg_b`` direction. Used for the
    corridor-deviation detector: how far a manifested merchant has strayed
    from the declared route leg.
    """

    d13 = haversine_m(seg_a, p) / EARTH_RADIUS_M
    if d13 == 0.0:
        return 0.0
    brg13 = math.radians(initial_bearing_deg(seg_a, p))
    brg12 = math.radians(initial_bearing_deg(seg_a, seg_b))
    return math.asin(math.sin(d13) * math.sin(brg13 - brg12)) * EARTH_RADIUS_M


def along_track_distance_m(p: LatLon, seg_a: LatLon, seg_b: LatLon) -> float:
    """Distance from ``seg_a`` to the foot of the perpendicular from ``p``."""

    d13 = haversine_m(seg_a, p) / EARTH_RADIUS_M
    xt = cross_track_distance_m(p, seg_a, seg_b) / EARTH_RADIUS_M
    inner = max(-1.0, min(1.0, math.cos(d13) / math.cos(xt)))
    return math.acos(inner) * EARTH_RADIUS_M


def distance_to_polyline_m(p: LatLon, line: list[LatLon]) -> tuple[float, int]:
    """Minimum distance from ``p`` to a polyline; returns (distance, seg index).

    The distance clamps to the nearest vertex when the perpendicular foot
    falls outside a segment, so an open corridor polyline behaves sensibly at
    its ends.
    """

    if len(line) < 2:
        raise ValueError("polyline needs at least two vertices")
    best = math.inf
    best_seg = 0
    for i in range(len(line) - 1):
        a, b = line[i], line[i + 1]
        seg_len = haversine_m(a, b)
        if seg_len == 0.0:
            d = haversine_m(p, a)
        else:
            along = along_track_distance_m(p, a, b)
            if along < 0.0:
                d = haversine_m(p, a)
            elif along > seg_len:
                d = haversine_m(p, b)
            else:
                d = abs(cross_track_distance_m(p, a, b))
        if d < best:
            best = d
            best_seg = i
    return best, best_seg


def point_in_polygon(p: LatLon, polygon: list[LatLon]) -> bool:
    """Ray-casting point-in-polygon on a lon/lat plane.

    Adequate for the geofence sizes here (a few tens of nm). The polygon is
    treated as closed; the last vertex need not repeat the first.
    """

    if len(polygon) < 3:
        return False
    x, y = p.lon, p.lat
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i].lon, polygon[i].lat
        xj, yj = polygon[j].lon, polygon[j].lat
        if (yi > y) != (yj > y):
            x_cross = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < x_cross:
                inside = not inside
        j = i
    return inside


def velocity_from_positions(
    a: LatLon, t_a: float, b: LatLon, t_b: float
) -> tuple[float, float]:
    """Speed (knots) and course (deg true) implied by two timestamped fixes."""

    dt = t_b - t_a
    if dt <= 0.0:
        raise ValueError("second fix must be later than the first")
    dist_m = haversine_m(a, b)
    sog_kn = m_to_nm(dist_m) / (dt / 3600.0)
    cog = initial_bearing_deg(a, b)
    return sog_kn, cog
