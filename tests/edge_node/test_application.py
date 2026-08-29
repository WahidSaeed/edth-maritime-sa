from pathlib import Path

import pytest

from maritime_sa.edge_node.application import EdgeNodeService
from maritime_sa.edge_node.domain import OperatorDecision


ROOT = Path(__file__).parents[2] / "fixtures"


def test_run_replay_survives_service_restart(tmp_path: Path):
    db_path = tmp_path / "edge.sqlite3"
    service = EdgeNodeService(fixtures_root=ROOT, db_path=db_path)

    run = service.create_run("scenario-a-01")

    assert run.state == "WAITING_FOR_CONFIRMATION"
    assert run.replay_runtime == "REPLAYED_MODEL_OUTPUT"
    assert run.rf_event.event_id == "rf-event-001"
    assert run.eo_detection.detection_id == "eo-det-001"

    reopened = EdgeNodeService(fixtures_root=ROOT, db_path=db_path).get_run(run.run_id)
    assert reopened.run_id == run.run_id
    assert reopened.state == "WAITING_FOR_CONFIRMATION"


def test_confirmation_explanation_decision_and_evidence_are_durable(tmp_path: Path):
    service = EdgeNodeService(fixtures_root=ROOT, db_path=tmp_path / "edge.sqlite3")
    run = service.create_run("scenario-a-01")

    confirmed = service.submit_waterline(run.run_id, (920, 470), "OPERATOR_CONFIRMED")

    assert confirmed.state == "WAITING_FOR_DECISION"
    assert confirmed.assessment.verdict == "UNEXPLAINED_CONTACT"
    assert confirmed.explanation.mode == "TEMPLATE_ONLY"
    assert confirmed.explanation.prompt_version == "edge-explainer-v1"

    completed = service.record_decision(run.run_id, "ACCEPT_ALERT", "Escalate to duty officer")

    assert isinstance(completed.decision, OperatorDecision)
    assert completed.state == "ALERT_STORED"
    assert completed.alert.delivery_status == "STORED_ONLY"
    assert completed.evidence.manifest_sha256
    assert service.verify_evidence(run.run_id).verified is True

    reopened = EdgeNodeService(fixtures_root=ROOT, db_path=tmp_path / "edge.sqlite3").get_run(run.run_id)
    assert reopened.alert.alert_id == completed.alert.alert_id
    assert reopened.evidence.manifest_sha256 == completed.evidence.manifest_sha256


def test_rejected_waterline_is_abstain_and_cannot_create_alert(tmp_path: Path):
    service = EdgeNodeService(fixtures_root=ROOT, db_path=tmp_path / "edge.sqlite3")
    run = service.create_run("scenario-a-01")

    rejected = service.submit_waterline(run.run_id, None, "OPERATOR_REJECTED")
    completed = service.record_decision(run.run_id, "ACCEPT_ALERT", "Rejected EO proposal")

    assert rejected.assessment.verdict == "ABSTAIN"
    assert rejected.observation.bearing_deg is None
    assert completed.state == "COMPLETED_NO_ALERT"
    assert completed.alert is None


def test_decision_before_confirmation_is_rejected(tmp_path: Path):
    service = EdgeNodeService(fixtures_root=ROOT, db_path=tmp_path / "edge.sqlite3")
    run = service.create_run("scenario-a-01")

    with pytest.raises(ValueError, match="WAITING_FOR_DECISION"):
        service.record_decision(run.run_id, "ACCEPT_ALERT", "too early")
