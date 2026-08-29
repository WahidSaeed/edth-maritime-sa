"""End-to-end checks against the seeded Greater Odesa scenario.

These pin the behaviours the challenge is scored on (build plan Sections 7,
8, 11): the fast contact leads the queue on time-to-impact, the ambient
jamming cluster is exculpated rather than alerted on, the shadow-fleet case
produces a dossier not a dispatch, and the forensic package is signed and
carries an explicit contra-evidence / limits section.
"""

import pytest

from maritime_sa.detectors import ActionClass
from maritime_sa.forensic import EXPORTS
from maritime_sa.pipeline import run_forensic, run_watch
from maritime_sa.retro import run_retro
from maritime_sa.scenario import build_watch_scene, historical_incident


@pytest.fixture(scope="module")
def watch():
    bundle = build_watch_scene()
    return bundle, run_watch(bundle.scene, bundle.feed)


def test_fast_contact_is_rank_one_and_time_critical(watch):
    _, result = watch
    top = result.prioritisation.queue[0]
    assert top.contact_id == "EO-FAST-01"
    assert top.time_critical and top.action_feasible
    assert top.recommended_action in (
        ActionClass.REQUEST_AIR_DEFENCE,
        ActionClass.WARN_MASTER,
    )
    assert top.seconds_to_deadline is not None and top.seconds_to_deadline > 0


def test_identity_spoofer_flagged_with_jam_immune_evidence(watch):
    bundle, result = watch
    q = {x.contact_id: x for x in result.prioritisation.queue}
    spoofer_id = f"AIS-{bundle.spoofer_mmsi}"
    assert spoofer_id in q
    item = q[spoofer_id]
    assert item.recommended_action is ActionClass.GENERATE_DOSSIER
    kinds = {t["provenance"].get("anomaly_class") for t in item.ledger["terms"]}
    assert "duplicate_mmsi" in kinds  # the identity-collision term is jam-immune


def test_ambient_jamming_cluster_is_not_alerted(watch):
    bundle, result = watch
    actionable = {x.contact_id for x in result.prioritisation.queue}
    monitoring = {x.contact_id for x in result.prioritisation.monitoring}
    for i in range(14):
        cid = f"AIS-{bundle.jammed_example_mmsi + i}"
        assert cid not in actionable, f"{cid} should not be in the dispatch queue"
    # the canonical example hull is present but only for monitoring, exculpated
    ex = f"AIS-{bundle.jammed_example_mmsi}"
    assert ex in monitoring
    item = next(x for x in result.prioritisation.monitoring if x.contact_id == ex)
    assert item.p_threat < 0.2
    assert item.interference_present


def test_shadow_fleet_case_produces_a_dossier_not_a_dispatch(watch):
    bundle, result = watch
    cid = f"AIS-{bundle.stolen_cargo_mmsi}"
    item = next(
        (x for x in result.prioritisation.queue if x.contact_id == cid), None
    )
    assert item is not None
    assert item.recommended_action is ActionClass.GENERATE_DOSSIER
    assert not item.time_critical


def test_no_engagement_actions_anywhere(watch):
    _, result = watch
    allowed = {a.value for a in ActionClass}
    for bucket in (result.prioritisation.queue, result.prioritisation.monitoring):
        for q in bucket:
            assert q.recommended_action.value in allowed
            assert "engage" not in q.recommended_action.value
            assert "weapon" not in q.recommended_action.value
            assert "fire" not in q.recommended_action.value


def test_forensic_package_is_signed_and_has_contra_and_limits():
    scene, incident, s1 = historical_incident()
    pkg = run_forensic(scene, incident, s1)
    assert pkg.verify()
    assert pkg.limits and any("SIMULATED" in x or "UNAVAILABLE" in x for x in pkg.limits)
    assert pkg.evidence_ledger is not None
    assert "contra_evidence" in pkg.evidence_ledger
    assert pkg.raw_evidence_hashes
    for shape, fn in EXPORTS.items():
        doc = fn(pkg)
        assert doc["shape"]
    # tamper detection
    pkg.limits.append("tampered")
    assert not pkg.verify()


def test_retro_validation_all_cases_pass():
    report = run_retro()
    failing = [c.case_id for c in report.cases if not c.passed]
    assert not failing, f"retro cases failed: {failing}"
    assert report.precision_at_5 >= 0.4
    assert report.brier < 0.2
