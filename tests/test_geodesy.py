import math

import pytest

from maritime_sa.geodesy import (
    LatLon,
    angular_diff_deg,
    cross_track_distance_m,
    destination,
    distance_to_polyline_m,
    haversine_m,
    initial_bearing_deg,
    m_to_nm,
    point_in_polygon,
    velocity_from_positions,
)

ODESA = LatLon(46.48, 30.74)


def test_haversine_symmetry_and_scale():
    a = LatLon(46.0, 30.0)
    b = LatLon(46.0, 31.0)
    d = haversine_m(a, b)
    assert haversine_m(b, a) == pytest.approx(d)
    # one degree of longitude at 46N ~ 77.3 km
    assert d == pytest.approx(77_300, rel=0.02)


def test_destination_roundtrip():
    start = ODESA
    dst = destination(start, 123.0, 5000.0)
    assert haversine_m(start, dst) == pytest.approx(5000.0, rel=1e-3)
    assert initial_bearing_deg(start, dst) == pytest.approx(123.0, abs=0.5)


def test_cross_track_sign():
    a = LatLon(45.0, 30.0)
    b = LatLon(45.0, 31.0)  # heading ~090
    left = LatLon(45.1, 30.5)   # north of an eastbound leg => left => negative
    right = LatLon(44.9, 30.5)
    assert cross_track_distance_m(left, a, b) < 0
    assert cross_track_distance_m(right, a, b) > 0


def test_distance_to_polyline_clamps_to_vertex():
    line = [LatLon(45.0, 30.0), LatLon(45.0, 31.0)]
    p = LatLon(45.0, 32.0)  # beyond the end
    d, seg = distance_to_polyline_m(p, line)
    assert seg == 0
    assert m_to_nm(d) == pytest.approx(m_to_nm(haversine_m(p, line[-1])))


def test_point_in_polygon_square():
    sq = [LatLon(0, 0), LatLon(0, 1), LatLon(1, 1), LatLon(1, 0)]
    assert point_in_polygon(LatLon(0.5, 0.5), sq)
    assert not point_in_polygon(LatLon(1.5, 0.5), sq)


def test_angular_diff_wraps():
    assert angular_diff_deg(350, 10) == pytest.approx(-20)
    assert angular_diff_deg(10, 350) == pytest.approx(20)


def test_velocity_from_positions():
    a = LatLon(46.0, 30.0)
    b = destination(a, 90.0, 1852.0)  # 1 nm east
    sog, cog = velocity_from_positions(a, 0.0, b, 3600.0)
    assert sog == pytest.approx(1.0, rel=1e-3)
    assert cog == pytest.approx(90.0, abs=0.5)
