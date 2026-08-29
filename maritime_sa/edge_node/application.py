from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from threading import RLock
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pydantic import Field

from .domain import (
    AlertEnvelope,
    AisContext,
    DecisionAction,
    EdgeModel,
    EoDetection,
    EoObservation,
    EvidenceArtifact,
    EvidenceManifest,
    ExplanationDraft,
    FusionAssessment,
    OperatorDecision,
    RfEvent,
    RunState,
    ScenarioManifest,
    VerificationResult,
)
from .fixtures import ScenarioData, load_scenario
from .fusion import fuse_assessment
from .geometry import solve_geometry
from .reasoning import build_explanation


class RunSnapshot(EdgeModel):
    run_id: str = Field(pattern=r"^run-[a-f0-9]{12}$")
    scenario_id: str
    scenario_name: str
    created_at: datetime
    updated_at: datetime
    state: RunState
    replay_runtime: str
    rf_event: RfEvent
    eo_detection: EoDetection
    ais_context: AisContext | None = None
    observation: EoObservation | None = None
    assessment: FusionAssessment | None = None
    explanation: ExplanationDraft | None = None
    decision: OperatorDecision | None = None
    alert: AlertEnvelope | None = None
    evidence: EvidenceManifest | None = None
    history: tuple[str, ...] = ()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _canonical_sha256(value: object) -> str:
    if isinstance(value, EdgeModel):
        value = value.model_dump(mode="json")
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class SQLiteRunStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS edge_runs (
                    run_id TEXT PRIMARY KEY,
                    state TEXT NOT NULL,
                    snapshot_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def save(self, snapshot: RunSnapshot) -> None:
        payload = json.dumps(snapshot.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO edge_runs(run_id, state, snapshot_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    state=excluded.state,
                    snapshot_json=excluded.snapshot_json,
                    updated_at=excluded.updated_at
                """,
                (snapshot.run_id, snapshot.state, payload, snapshot.updated_at.isoformat()),
            )

    def get(self, run_id: str) -> RunSnapshot:
        with self._connect() as connection:
            row = connection.execute("SELECT snapshot_json FROM edge_runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise ValueError("RUN_NOT_FOUND")
        return RunSnapshot.model_validate(json.loads(row["snapshot_json"]))


def _artifact(name: str, value: object) -> EvidenceArtifact:
    return EvidenceArtifact(name=name, sha256=_canonical_sha256(value))


class EdgeNodeService:
    def __init__(self, *, fixtures_root: Path, db_path: Path | None = None):
        self.fixtures_root = fixtures_root
        self._transition_lock = RLock()
        configured_db = os.environ.get("MARITIME_EDGE_DB", "var/edge-node.sqlite3")
        self.store = SQLiteRunStore(db_path or Path(configured_db))

    def list_scenarios(self) -> tuple[ScenarioManifest, ...]:
        if not self.fixtures_root.is_dir():
            return ()
        manifests: list[ScenarioManifest] = []
        for path in sorted(self.fixtures_root.iterdir()):
            if path.is_dir() and not path.is_symlink():
                try:
                    manifests.append(load_scenario(self.fixtures_root, path.name).manifest)
                except ValueError:
                    continue
        return tuple(manifests)

    def create_run(self, scenario_id: str) -> RunSnapshot:
        scenario = load_scenario(self.fixtures_root, scenario_id)
        now = _now()
        run_id = f"run-{uuid4().hex[:12]}"
        snapshot = RunSnapshot(
            run_id=run_id,
            scenario_id=scenario.manifest.scenario_id,
            scenario_name=scenario.manifest.display_name,
            created_at=now,
            updated_at=now,
            state="WAITING_FOR_CONFIRMATION",
            replay_runtime=scenario.manifest.optical_model.runtime,
            rf_event=min(scenario.rf_events, key=lambda event: event.observed_at),
            eo_detection=min(scenario.eo_detections, key=lambda detection: detection.observed_at),
            ais_context=scenario.ais_context,
            history=("VALIDATED", "REPLAYED_MODEL_OUTPUT", "RF_EVENT_STORED", "EO_PROPOSAL_READY"),
        )
        self.store.save(snapshot)
        return snapshot

    def get_run(self, run_id: str) -> RunSnapshot:
        return self.store.get(run_id)

    def submit_waterline(
        self,
        run_id: str,
        waterline_pixel: tuple[int, int] | None,
        confirmation: str,
    ) -> RunSnapshot:
        with self._transition_lock:
            return self._submit_waterline(run_id, waterline_pixel, confirmation)

    def _submit_waterline(
        self,
        run_id: str,
        waterline_pixel: tuple[int, int] | None,
        confirmation: str,
    ) -> RunSnapshot:
        current = self.get_run(run_id)
        if current.state != "WAITING_FOR_CONFIRMATION":
            raise ValueError("WAITING_FOR_CONFIRMATION")
        scenario = load_scenario(self.fixtures_root, current.scenario_id)
        observation = solve_geometry(
            scenario.calibration,
            detection=current.eo_detection,
            waterline_pixel=waterline_pixel,
            confirmation=confirmation,  # type: ignore[arg-type]
        )
        assessment = fuse_assessment(
            run_id=current.run_id,
            event=current.rf_event,
            observation=observation,
            ais=current.ais_context,
            ruleset_sha256=scenario.manifest.rules.sha256,
        )
        explanation = build_explanation(assessment, observation, scenario.manifest)
        updated = current.model_copy(
            update={
                "updated_at": _now(),
                "state": "WAITING_FOR_DECISION",
                "observation": observation,
                "assessment": assessment,
                "explanation": explanation,
                "history": current.history + ("GEOMETRY_COMPUTED", "FUSED", "EXPLANATION_READY"),
            }
        )
        self.store.save(updated)
        return updated

    def record_decision(self, run_id: str, action: DecisionAction, rationale: str) -> RunSnapshot:
        with self._transition_lock:
            return self._record_decision(run_id, action, rationale)

    def _record_decision(self, run_id: str, action: DecisionAction, rationale: str) -> RunSnapshot:
        current = self.get_run(run_id)
        if current.state != "WAITING_FOR_DECISION":
            raise ValueError("WAITING_FOR_DECISION")
        if current.assessment is None or current.explanation is None or current.observation is None:
            raise ValueError("INCOMPLETE_ASSESSMENT")
        decision = OperatorDecision(
            decision_id=f"decision-{uuid4().hex[:12]}",
            run_id=current.run_id,
            action=action,
            rationale=rationale,
            decided_at=_now(),
        )
        decided = current.model_copy(
            update={
                "updated_at": _now(),
                "decision": decision,
                "history": current.history + ("DECISION_RECORDED",),
            }
        )
        self.store.save(decided)

        alert = None
        if current.assessment.verdict == "UNEXPLAINED_CONTACT" and action in {"ACCEPT_ALERT", "MODIFY_ALERT"}:
            alert = AlertEnvelope(
                alert_id=f"alert-{uuid4().hex[:12]}",
                run_id=current.run_id,
                assessment_id=current.assessment.assessment_id,
                title="Unexplained RF/EO contact",
                body=current.explanation.summary,
                severity="HIGH" if action == "ACCEPT_ALERT" else "MEDIUM",
                created_at=_now(),
            )
        final_state: RunState = "ALERT_STORED" if alert is not None else "COMPLETED_NO_ALERT"
        final = decided.model_copy(
            update={
                "updated_at": _now(),
                "state": final_state,
                "alert": alert,
                "evidence": self._build_evidence(decided, alert),
                "history": decided.history + (("ALERT_STORED",) if alert is not None else ("COMPLETED_NO_ALERT",)),
            }
        )
        self.store.save(final)
        return final

    def _build_evidence(self, snapshot: RunSnapshot, alert: AlertEnvelope | None) -> EvidenceManifest:
        scenario = load_scenario(self.fixtures_root, snapshot.scenario_id)
        artifacts = [
            EvidenceArtifact(name="rf_events", sha256=scenario.manifest.rf_events.sha256),
            EvidenceArtifact(name="eo_media", sha256=scenario.manifest.eo_media.sha256),
            EvidenceArtifact(name="calibration", sha256=scenario.manifest.camera_calibration.sha256),
            EvidenceArtifact(name="rules", sha256=scenario.manifest.rules.sha256),
            EvidenceArtifact(name="optical_model", sha256=scenario.manifest.optical_model.artifact_sha256),
            _artifact("assessment", snapshot.assessment),
            _artifact("explanation", snapshot.explanation),
            _artifact("decision", snapshot.decision),
        ]
        if alert is not None:
            artifacts.append(_artifact("alert", alert))
        manifest_id = f"evidence-{snapshot.run_id}"
        manifest_body = {
            "manifest_id": manifest_id,
            "run_id": snapshot.run_id,
            "artifacts": [item.model_dump(mode="json") for item in artifacts],
        }
        return EvidenceManifest(
            manifest_id=manifest_id,
            run_id=snapshot.run_id,
            artifacts=tuple(artifacts),
            manifest_sha256=_canonical_sha256(manifest_body),
        )

    def verify_evidence(self, run_id: str) -> VerificationResult:
        snapshot = self.get_run(run_id)
        if snapshot.evidence is None or snapshot.decision is None:
            raise ValueError("EVIDENCE_NOT_READY")
        expected = self._build_evidence(snapshot, snapshot.alert)
        verified = expected == snapshot.evidence
        return VerificationResult(
            run_id=run_id,
            verified=verified,
            manifest_sha256=snapshot.evidence.manifest_sha256,
        )
