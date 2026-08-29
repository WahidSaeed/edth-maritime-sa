"""Neighbourhood peer-independence and anisotropy guards.

Tech-doc Section 6.4 names two failure modes the raw (k, n) binomial count in
maritime_sa.spoofing.neighbourhood_test cannot see on its own:

* peer independence -- a nearby hull sharing the suspect's flag state is not
  a fully independent witness (AIS carries no operator field; flag is the
  closest free proxy). But the filter must drop correlated NOISE, not the
  only evidence there is -- see the regression case below, drawn directly
  from the seeded scenario's ~14-hull jamming cluster, which all share one
  flag (MID 273 = Russia).
* anisotropy -- a shore jammer's affected-peer cloud is directional. This
  only matters before an ISOLATED (incriminating) verdict; a real regional
  footprint is anisotropic too, just from coastline geography, and must not
  be re-litigated.
"""

from maritime_sa.ais import AisFeed, AisPositionReport
from maritime_sa.geodesy import LatLon, destination
from maritime_sa.pipeline import _neighbourhood_for, _neighbourhood_peers
from maritime_sa.spoofing import neighbourhood_assessment

CENTRE = LatLon(45.0, 30.0)
SUSPECT_MMSI = 273000001  # MID 273 = Russia
SUSPECT_T = 1_000_000.0


def _report(mmsi: int, pos: LatLon, *, anomalous: bool, t: float = SUSPECT_T) -> AisPositionReport:
    return AisPositionReport(
        mmsi=mmsi, t=t, lat=pos.lat, lon=pos.lon, sog_kn=10.0, cog_deg=90.0,
        utc_second=60 if anomalous else 5, position_accuracy=True,
    )


def _feed(reports: list[AisPositionReport]) -> AisFeed:
    return AisFeed(positions=reports)


# ---------------------------------------------------------------------------
# Independence
# ---------------------------------------------------------------------------

def test_independence_filter_drops_a_small_correlated_cohort():
    # 2 same-flag (273) peers anomalous, alongside 10 different-flag (264 =
    # Romania) peers of which 8 are anomalous -- a small correlated add-on
    # riding on an otherwise-independent regional pattern. Dropping the pair
    # still leaves most of the anomalous evidence intact.
    reports = []
    for i in range(2):
        pos = destination(CENTRE, 10.0 * i, 5_000.0)
        reports.append(_report(SUSPECT_MMSI + 1 + i, pos, anomalous=True))
    for i in range(10):
        pos = destination(CENTRE, 30.0 * i, 5_000.0)
        reports.append(_report(264000001 + i, pos, anomalous=i < 8))

    peers = _neighbourhood_peers(_feed(reports), SUSPECT_MMSI, CENTRE, SUSPECT_T, "Russia", radius_nm=40.0)
    assessment = neighbourhood_assessment(peers, p_ambient=0.6)

    assert assessment.independence_ok
    assert assessment.dropped_same_flag == 2
    assert assessment.result.n == 10  # the two same-flag peers were excluded
    assert assessment.result.k == 8


def test_independence_filter_falls_back_when_the_cohort_is_the_evidence():
    # Regression: every anomalous peer shares the suspect's flag (the seeded
    # scenario's whole 14-hull jamming cluster is MID 273). Dropping them
    # would leave only unrelated, unaffected bystanders of other flags --
    # manufacturing a false ISOLATED reading out of ships that were never in
    # the affected zone. The filter must recognise this and fall back.
    reports = []
    for i in range(13):
        pos = destination(CENTRE, 10.0 * i, 5_000.0)
        reports.append(_report(SUSPECT_MMSI + 1 + i, pos, anomalous=True))
    for i in range(6):
        pos = destination(CENTRE, 200.0 + 5.0 * i, 5_000.0)
        reports.append(_report(264000001 + i, pos, anomalous=False))

    peers = _neighbourhood_peers(_feed(reports), SUSPECT_MMSI, CENTRE, SUSPECT_T, "Russia", radius_nm=40.0)
    assessment = neighbourhood_assessment(peers, p_ambient=0.6)

    assert not assessment.independence_ok
    assert assessment.result.n == len(peers)  # fell back to the full, unfiltered set
    assert assessment.result.k == 13
    assert assessment.result.llr_db < 0  # correctly exculpatory, not manufactured-isolated


# ---------------------------------------------------------------------------
# Anisotropy -- only re-checked before an ISOLATED (incriminating) verdict
# ---------------------------------------------------------------------------

def test_anisotropic_isolated_reading_triggers_a_wider_look():
    # 4 anomalous peers clustered in one bearing sector (a jammer shadow)
    # among 16 clean peers spread around the compass -- llr is ISOLATED
    # (incriminating) at (k=4, n=20). Widening the radius brings six more
    # anomalous peers into view, in the same sector, that the narrow look
    # could not see.
    reports = []
    for i in range(4):
        pos = destination(CENTRE, 40.0 + i * 2.0, 5_000.0)
        reports.append(_report(SUSPECT_MMSI + 1 + i, pos, anomalous=True))
    for i in range(16):
        pos = destination(CENTRE, i * 22.5, 5_000.0)
        reports.append(_report(264000001 + i, pos, anomalous=False))
    far = []
    for i in range(6):
        pos = destination(CENTRE, 40.0 + i * 2.0, 100_000.0)  # ~54 nm: outside 40nm, inside 80nm
        far.append(_report(SUSPECT_MMSI + 100 + i, pos, anomalous=True))

    feed = _feed(reports + far)
    narrow_peers = _neighbourhood_peers(feed, SUSPECT_MMSI, CENTRE, SUSPECT_T, "Russia", radius_nm=40.0)
    narrow = neighbourhood_assessment(narrow_peers, p_ambient=0.6)
    assert narrow.result.llr_db > 0  # naive read: isolated / incriminating
    assert narrow.anisotropic

    widened = _neighbourhood_for(feed, SUSPECT_MMSI, CENTRE, SUSPECT_T, 0.6)
    assert widened.radius_widened
    assert widened.n_peers_seen > narrow.n_peers_seen


def test_zero_peers_does_not_fabricate_a_neighbourhood_verdict():
    # A contact with an anomalous fix but literally no other AIS traffic in
    # range. neighbourhood_test() clamps n up to 1 internally so the
    # binomial math never divides by zero -- so NeighbourhoodResult.n is
    # NEVER 0, even here. The pipeline must gate on the real, unclamped
    # n_peers_seen, not on result.n: gating on result.n would fabricate a
    # "0 of 1 nearby tracks degraded -- isolated" accusation out of a
    # contact that has no neighbours in range at all.
    suspect = _report(SUSPECT_MMSI, CENTRE, anomalous=True)
    feed = _feed([suspect])

    assessment = _neighbourhood_for(feed, SUSPECT_MMSI, CENTRE, SUSPECT_T, 0.6)

    assert assessment.n_peers_seen == 0
    assert assessment.result.n == 1  # the clamp -- looks like real data if you trust it
    assert assessment.result.llr_db > 0  # would read as ISOLATED if trusted

    # this is what assess_all_gnss must key off before calling assess_gnss
    assert not (assessment.n_peers_seen > 0)


def test_anisotropic_regional_reading_is_not_re_checked():
    # Same directional clustering, but now most neighbours confirm the
    # anomaly -- llr is REGIONAL (exculpatory) at (k=12, n=15). A real
    # regional footprint sitting along one side of the suspect is ordinary
    # coastline geography, not a narrow jammer lobe, so it must not trigger
    # a wider look.
    reports = []
    for i in range(12):
        pos = destination(CENTRE, 40.0 + i * 2.0, 5_000.0)
        reports.append(_report(264000001 + i, pos, anomalous=True))
    for i in range(3):
        pos = destination(CENTRE, 200.0 + i * 5.0, 5_000.0)
        reports.append(_report(264100001 + i, pos, anomalous=False))

    feed = _feed(reports)
    narrow_peers = _neighbourhood_peers(feed, SUSPECT_MMSI, CENTRE, SUSPECT_T, "Russia", radius_nm=40.0)
    narrow = neighbourhood_assessment(narrow_peers, p_ambient=0.6)
    assert narrow.result.llr_db < 0  # naive read: regional / exculpatory
    assert narrow.anisotropic  # the clustering is real, just not incriminating

    result = _neighbourhood_for(feed, SUSPECT_MMSI, CENTRE, SUSPECT_T, 0.6)
    assert not result.radius_widened
    assert result.result.llr_db < 0
