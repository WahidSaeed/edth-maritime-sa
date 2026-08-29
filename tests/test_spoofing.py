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


def _real_reports(mmsi, start, n=60, dt=60.0):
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


def test_fingerprints_separate_synthetic_from_real():
    syn = synthetic_fingerprints(_frozen_reports(1, LatLon(46.0, 31.0)))
    real = synthetic_fingerprints(_real_reports(2, LatLon(46.0, 30.0)))
    assert "fingerprint" in syn.verdict.lower() and "present" in syn.verdict
    assert real.lag1_autocorr is not None and real.lag1_autocorr > 0.5
    assert "no synthetic-track fingerprint" in real.verdict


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
