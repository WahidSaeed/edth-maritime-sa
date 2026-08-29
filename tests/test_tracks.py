import pytest

from maritime_sa.ais import AisFeed, AisPositionReport
from maritime_sa.geodesy import LatLon, destination
from maritime_sa.tracks import GapClass, TrackEngine


def _leg(mmsi, start, bearing, speed_kn, t0, n, dt=60.0, gap=None):
    out = []
    step_m = speed_kn * 0.514444 * dt
    pos = start
    for i in range(n):
        t = t0 + i * dt
        if gap and gap[0] <= t <= gap[1]:
            pos = destination(pos, bearing, step_m)
            continue
        out.append(AisPositionReport(mmsi=mmsi, t=t, lat=pos.lat, lon=pos.lon,
                                     sog_kn=speed_kn, cog_deg=bearing, utc_second=5,
                                     position_accuracy=True))
        pos = destination(pos, bearing, step_m)
    return out


def test_derived_kinematics_match_reported():
    feed = AisFeed(positions=_leg(111111111, LatLon(46.0, 30.0), 90.0, 12.0, 0.0, 40))
    tr = TrackEngine().build(feed)[111111111]
    mid = tr.points[20]
    assert mid.derived_sog_kn == pytest.approx(12.0, rel=0.05)
    assert mid.derived_cog_deg == pytest.approx(90.0, abs=1.0)


def test_gap_unexplained_by_default():
    pos = _leg(222222222, LatLon(46.0, 30.0), 90.0, 12.0, 0.0, 120,
               gap=(1800.0, 5400.0))  # 60 min silence
    tr = TrackEngine().build(AisFeed(positions=pos))[222222222]
    assert len(tr.gaps) == 1
    assert tr.gaps[0].classification is GapClass.UNEXPLAINED
    assert tr.gaps[0].ledger_term().delta_db > 0


def test_gap_defensive_silence_when_manifested():
    pos = _leg(272000001, LatLon(46.0, 30.0), 90.0, 12.0, 0.0, 120, gap=(1800.0, 5400.0))
    eng = TrackEngine(manifest_silence_fn=lambda m, t, p: m == 272000001)
    tr = eng.build(AisFeed(positions=pos))[272000001]
    assert tr.gaps[0].classification is GapClass.DEFENSIVE_SILENCE
    term = tr.gaps[0].ledger_term()
    assert term.delta_db < 0  # exculpatory


def test_gap_receiver_coverage_from_fleetwide_dropout():
    # two hulls near each other, both silent in the same window
    a = _leg(333333333, LatLon(46.0, 30.0), 90.0, 10.0, 0.0, 120, gap=(1800.0, 5400.0))
    b = _leg(444444444, LatLon(46.02, 30.0), 90.0, 10.0, 0.0, 120, gap=(1800.0, 5400.0))
    tr = TrackEngine().build(AisFeed(positions=a + b))[333333333]
    assert tr.gaps[0].classification is GapClass.RECEIVER_COVERAGE


def test_point_at_refuses_to_interpolate_across_long_gap():
    pos = _leg(555555555, LatLon(46.0, 30.0), 90.0, 12.0, 0.0, 200, gap=(1800.0, 7200.0))
    tr = TrackEngine().build(AisFeed(positions=pos))[555555555]
    assert tr.point_at(4500.0) is None       # inside a 90-min gap
    assert tr.point_at(600.0) is not None
