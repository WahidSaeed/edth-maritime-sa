import pytest

from maritime_sa.ais import AisPositionReport
from maritime_sa.geodesy import LatLon, destination
from maritime_sa.interference import InterferenceSample
from maritime_sa.spoofing import (
    AnomalyClass,
    JAMMING_CAN_CAUSE,
    assess_gnss,
    is_jam_immune,
    neighbourhood_test,
    synthetic_fingerprints,
)


def test_causal_table_matches_tech_doc():
    # jam-immune rows
    for cls in (
        AnomalyClass.DUPLICATE_MMSI,
        AnomalyClass.INVALID_IDENTITY,
        AnomalyClass.IDENTITY_CHURN,
        AnomalyClass.DIMENSION_MISMATCH,
        AnomalyClass.VELOCITY_CONTRADICTED,
    ):
        assert is_jam_immune(cls)
    # jamming-caused rows
    for cls in (
        AnomalyClass.FROZEN_POSITION,
        AnomalyClass.POSITION_JUMP,
        AnomalyClass.DEGRADED_ACCURACY,
        AnomalyClass.ON_LAND,
    ):
        assert JAMMING_CAN_CAUSE[cls]
        assert not is_jam_immune(cls)


def test_neighbourhood_worked_examples():
    # tech doc: N=15, p_amb=0.7, p_0=0.05
    hi = neighbourhood_test(14, 15, p_ambient=0.7)
    lo = neighbourhood_test(1, 15, p_ambient=0.7)
    assert hi.llr_db < -10        # 14/15 degrade together -> exculpatory
    assert lo.llr_db > 5          # lone hull -> incriminating
    assert hi.verdict == "environment-attributed"
    assert lo.verdict == "adversarial"


def _frozen_reports(mmsi, centre, n=30, dt=60.0):
    lat, lon = round(centre.lat, 3), round(centre.lon, 3)
    return [
        AisPositionReport(mmsi=mmsi, t=i * dt, lat=lat, lon=lon, sog_kn=12.0,
                          cog_deg=30.0, utc_second=5, position_accuracy=True)
        for i in range(n)
    ]


def _real_reports(mmsi, start, n=60, dt=10.0):
    import random

    rng = random.Random(1)
    e = nn = 0.0
    out = []
    pos = start
    for i in range(n):
        e = 0.85 * e + rng.gauss(0, 4)
        nn = 0.85 * nn + rng.gauss(0, 4)
        p = destination(destination(pos, 90.0, e), 0.0, nn)
        out.append(AisPositionReport(mmsi=mmsi, t=i * dt, lat=p.lat, lon=p.lon,
                                     sog_kn=10.0, cog_deg=90.0, utc_second=5,
                                     position_accuracy=True))
        pos = destination(pos, 90.0, 10.0 * 0.514444 * dt)
    return out


def _synthetic_underway_reports(mmsi, start, n=60, dt=10.0):
    """A generated track that is genuinely underway on a high-rate feed.

    Straight leg at 10 kn, position snapped to a coarse grid and jittered with
    white noise -- the generator artefacts the fingerprints look for, on a hull
    that passes the calibration guards.
    """

    import random

    rng = random.Random(7)
    out = []
    pos = start
    for i in range(n):
        p = destination(destination(pos, 90.0, rng.gauss(0, 3)), 0.0, rng.gauss(0, 3))
        out.append(AisPositionReport(mmsi=mmsi, t=i * dt,
                                     lat=round(p.lat, 4), lon=round(p.lon, 4),
                                     sog_kn=10.0, cog_deg=90.0, utc_second=5,
                                     position_accuracy=True))
        pos = destination(pos, 90.0, 10.0 * 0.514444 * dt)
    return out


def test_fingerprints_separate_synthetic_from_real():
    syn = synthetic_fingerprints(_synthetic_underway_reports(1, LatLon(46.0, 31.0)))
    real = synthetic_fingerprints(_real_reports(2, LatLon(46.0, 30.0)))
    assert syn.applicable and real.applicable
    assert "fingerprint" in syn.verdict.lower() and "present" in syn.verdict
    assert real.lag1_autocorr is not None and real.lag1_autocorr > 0.5
    assert "no synthetic-track fingerprint" in real.verdict


def test_moored_hull_is_not_a_spoofer():
    """A ship at its berth has near-zero jitter because it is not moving.

    Without the underway guard this is the single largest source of false
    positives on real traffic: the synthetic-motion tests read a stationary
    hull's receiver noise as a simulator signature.
    """

    fp = synthetic_fingerprints(_frozen_reports(1, LatLon(46.0, 31.0), dt=10.0))
    assert not fp.underway
    assert not fp.applicable
    assert fp.lag1_autocorr is None and fp.lsb_chi2_p is None
    assert "not applicable" in fp.verdict and "not underway" in fp.verdict


def test_decimated_feed_is_not_a_spoofer():
    """A clean autopilot leg looks 'too regular' once the feed is sampled slowly.

    Same rule: the tests are suppressed, not passed.
    """

    fp = synthetic_fingerprints(_real_reports(2, LatLon(46.0, 30.0), dt=60.0))
    assert fp.underway and not fp.high_rate
    assert not fp.applicable
    assert "feed decimated" in fp.verdict


def test_guarded_track_is_recorded_as_a_limit_not_an_exoneration():
    """P4: blind is not clear. A suppressed test must not read as a pass."""

    a = assess_gnss(contact_id="C", reports=_frozen_reports(273123456, LatLon(46.0, 31.0), dt=10.0))
    assert not a.fingerprints.applicable
    # It appears as a stated limit ...
    assert any("fingerprints not evaluated" in lim for lim in a.limits)
    # ... and never as a rejected hypothesis, which would read as "we checked, it's fine".
    assert not any("machine-generated" in r.hypothesis for r in a.rejected)


def test_assess_gnss_exculpates_under_ambient_denial_but_keeps_jam_immune():
    reports = _frozen_reports(273123456, LatLon(45.95, 30.85))
    strong_field = InterferenceSample(mean=0.7, variance=0.01, contributions={"adsb": 0.7})
    a = assess_gnss(
        contact_id="C1",
        reports=reports,
        neighbourhood_k=13,
        neighbourhood_n=15,
        interference=strong_field,
        declared_loa_m=180.0,
        observed_loa_m=180.0,
    )
    # neighbourhood term should be strongly negative (ambient)
    nb = [t for t in a.terms if "neighbourhood" in t.name][0]
    assert nb.delta_db < 0

    # now the same frozen hull but ALONE and with a duplicate MMSI 40 nm away
    b = assess_gnss(
        contact_id="C2",
        reports=reports,
        duplicate_mmsi_positions=[(destination(LatLon(45.95, 30.85), 90.0, 74000.0), 29 * 60 - 30)],
        neighbourhood_k=1,
        neighbourhood_n=15,
        interference=strong_field,
    )
    assert b.terms  # has terms
    dup = [t for t in b.terms if t.provenance.get("anomaly_class") == "duplicate_mmsi"]
    assert dup and dup[0].jam_immune and dup[0].delta_db > 10


# --------------------------------------------------------------------------
# Self-consistency: reported motion vs observed motion
# --------------------------------------------------------------------------

def test_frozen_spoof_is_caught_even_though_fingerprints_are_guarded_off():
    """A hull claiming 12 kn from a position that has not moved.

    The calibration guards refuse to fingerprint it -- correctly, it is not
    underway by displacement -- so the contradiction has to be scored directly
    or the guards would turn a false positive on moored traffic into a false
    negative on the frozen spoof.
    """

    a = assess_gnss(contact_id="C", reports=_frozen_reports(273123456, LatLon(46.0, 31.0), dt=10.0))
    frozen = [t for t in a.terms if t.provenance.get("anomaly_class") == "frozen_position"]
    assert frozen, [t.name for t in a.terms]
    assert frozen[0].delta_db > 0
    assert "has moved 0 m" in frozen[0].name


def test_vessel_swinging_at_anchor_is_not_frozen():
    """0.3 kn over 90 minutes 'implies' several hundred metres it never meant
    to travel. Anchored is not frozen."""

    reports = [
        AisPositionReport(mmsi=352001777, t=i * 60.0,
                          lat=46.0 + 0.0000005 * (i % 7), lon=31.0 + 0.0000005 * (i % 5),
                          sog_kn=0.3, cog_deg=90.0, utc_second=5, position_accuracy=True)
        for i in range(90)
    ]
    a = assess_gnss(contact_id="ANCHORED", reports=reports)
    assert not [t for t in a.terms if t.provenance.get("anomaly_class") == "frozen_position"]


def test_kinematic_checks_do_not_measure_an_ais_gap():
    """A dark stretch then a reappearance 6 nm away is a gap, not a teleport.

    Measuring first fix to last fix across 50 hours of silence scores the
    silence twice -- the gap classifier already has it.
    """

    from maritime_sa.spoofing import _contiguous_run

    before = [
        AisPositionReport(mmsi=352001999, t=i * 60.0, lat=46.0, lon=31.0,
                          sog_kn=0.3, cog_deg=90.0, utc_second=5, position_accuracy=True)
        for i in range(20)
    ]
    after = [
        AisPositionReport(mmsi=352001999, t=180000.0 + i * 60.0, lat=46.1, lon=31.1,
                          sog_kn=0.3, cog_deg=90.0, utc_second=5, position_accuracy=True)
        for i in range(20)
    ]
    run = _contiguous_run(before + after)
    assert len(run) == 20
    assert run[-1].t - run[0].t < 3600.0

    a = assess_gnss(contact_id="SHADOW", reports=before + after)
    assert not [t for t in a.terms if t.provenance.get("anomaly_class") == "position_jump"]


def test_the_same_frozen_position_is_a_spoofer_alone_and_a_victim_in_a_crowd():
    """The causal table doing its job on the new term.

    Identical kinematics; only the neighbourhood differs. That is the whole
    Black Sea discriminator in one assertion.
    """

    reports = _frozen_reports(273123456, LatLon(45.95, 30.85), dt=10.0)
    field = InterferenceSample(mean=0.7, variance=0.01, contributions={"adsb": 0.7})

    alone = assess_gnss(contact_id="ALONE", reports=reports, neighbourhood_k=1,
                        neighbourhood_n=18, interference=field)
    crowd = assess_gnss(contact_id="CROWD", reports=reports, neighbourhood_k=13,
                        neighbourhood_n=18, interference=field)

    assert sum(t.delta_db for t in alone.terms) > sum(t.delta_db for t in crowd.terms)
    assert any("degrading together" in t.name for t in crowd.terms)
    assert any("isolated" in t.name for t in alone.terms)
