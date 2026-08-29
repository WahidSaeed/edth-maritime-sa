from pathlib import Path

from fastapi.testclient import TestClient

import maritime_sa.edge_node.api as edge_api
from maritime_sa.api import app
from maritime_sa.edge_node.application import EdgeNodeService


ROOT = Path(__file__).parents[2] / "fixtures"


def _client(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        edge_api,
        "_EDGE_SERVICE",
        EdgeNodeService(fixtures_root=ROOT, db_path=tmp_path / "edge.sqlite3"),
    )
    return TestClient(app)


def test_edge_api_runs_confirmation_and_stores_alert(tmp_path: Path, monkeypatch):
    client = _client(tmp_path, monkeypatch)

    scenarios = client.get("/api/v1/scenarios")
    assert scenarios.status_code == 200
    assert scenarios.json()["scenarios"][0]["scenario_id"] == "scenario-a-01"

    created = client.post("/api/v1/runs", json={"scenario_id": "scenario-a-01"})
    assert created.status_code == 201
    run_id = created.json()["run_id"]

    confirmed = client.post(
        f"/api/v1/runs/{run_id}/waterline",
        json={"waterline_pixel": [920, 470], "confirmation": "OPERATOR_CONFIRMED"},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["assessment"]["verdict"] == "UNEXPLAINED_CONTACT"

    decided = client.post(
        f"/api/v1/runs/{run_id}/decision",
        json={"action": "ACCEPT_ALERT", "rationale": "Escalate to duty officer"},
    )
    assert decided.status_code == 200
    assert decided.json()["alert"]["delivery_status"] == "STORED_ONLY"

    verified = client.post(f"/api/v1/runs/{run_id}/verify")
    assert verified.status_code == 200
    assert verified.json()["verified"] is True


def test_edge_api_rejects_unknown_run_without_leaking_paths(tmp_path: Path, monkeypatch):
    client = _client(tmp_path, monkeypatch)

    response = client.get("/api/v1/runs/run-000000000000")

    assert response.status_code == 404
    assert response.json() == {"detail": {"code": "RUN_NOT_FOUND"}}
