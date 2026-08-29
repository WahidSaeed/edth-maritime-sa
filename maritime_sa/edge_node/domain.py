from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


SourceLabel = Literal["SIMULATED", "REPLAYED_PUBLIC", "DERIVED"]
ModelRuntime = Literal["ONNX_RUNTIME_CPU", "REPLAYED_MODEL_OUTPUT"]
Verdict = Literal["MATCH", "UNEXPLAINED_CONTACT", "ABSTAIN"]
Confirmation = Literal["OPERATOR_CONFIRMED", "OPERATOR_MOVED", "OPERATOR_REJECTED"]
RangeStatus = Literal["INTERVAL_AVAILABLE", "RANGE_UNAVAILABLE"]
EvidenceKind = Literal["RF", "EO", "GEOMETRY", "AIS_CONTEXT", "QUALITY", "LIMITATION"]
ConfidenceBand = Literal["LOW", "MEDIUM", "HIGH"]
RunState = Literal["WAITING_FOR_CONFIRMATION", "WAITING_FOR_DECISION", "ALERT_STORED", "COMPLETED_NO_ALERT"]
DecisionAction = Literal["ACCEPT_ALERT", "MODIFY_ALERT", "REJECT_ALERT", "DEFER"]


class EdgeModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelRef(EdgeModel):
    model_id: str = Field(min_length=1, max_length=120)
    relative_path: str = Field(pattern=r"^[A-Za-z0-9._/-]{1,200}$")
    artifact_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    runtime: ModelRuntime
    runtime_version: str = Field(min_length=1, max_length=40)
    preprocessing_version: str = Field(min_length=1, max_length=40)


class FileRef(EdgeModel):
    relative_path: str = Field(pattern=r"^[A-Za-z0-9._/-]{1,200}$")
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    media_type: str = Field(min_length=3, max_length=100)
    source_label: SourceLabel


class ScenarioManifest(EdgeModel):
    schema_version: Literal["1.0"] = "1.0"
    scenario_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    display_name: str = Field(min_length=1, max_length=100)
    scenario_kind: Literal["SCENARIO_A_UNEXPLAINED_CONTACT"]
    rf_events: FileRef
    eo_media: FileRef
    camera_calibration: FileRef
    ais_context: FileRef | None = None
    rules: FileRef
    optical_model: ModelRef
    reasoner_mode: Literal["LOCAL_OLLAMA", "TEMPLATE_ONLY"] = "TEMPLATE_ONLY"
    reasoner_model_id: str | None = Field(default=None, max_length=120)
    reasoner_model_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    prompt_version: str = Field(default="edge-explainer-v1", min_length=1, max_length=40)

    @model_validator(mode="after")
    def reasoner_identity(self) -> "ScenarioManifest":
        has_id = self.reasoner_model_id is not None
        has_digest = self.reasoner_model_digest is not None
        if self.reasoner_mode == "LOCAL_OLLAMA" and (not has_id or not has_digest):
            raise ValueError("LOCAL_OLLAMA requires reasoner_model_id and reasoner_model_digest")
        if self.reasoner_mode == "TEMPLATE_ONLY" and (has_id or has_digest):
            raise ValueError("TEMPLATE_ONLY requires null reasoner identity")
        return self


class RfEvent(EdgeModel):
    schema_version: Literal["1.0"] = "1.0"
    event_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    observed_at: AwareDatetime
    band_label: str = Field(min_length=1, max_length=40)
    bearing_center_deg: float = Field(ge=0, lt=360)
    bearing_half_width_deg: float = Field(gt=0, le=180)
    confidence: float = Field(ge=0, le=1)
    generator_version: str = Field(min_length=1, max_length=40)
    seed: int = Field(ge=0, le=2_147_483_647)
    source_label: Literal["SIMULATED"]


class EoDetection(EdgeModel):
    schema_version: Literal["1.0"] = "1.0"
    detection_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    frame_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    observed_at: AwareDatetime
    bbox_pixels: tuple[int, int, int, int]
    class_label: Literal["VESSEL_LIKE"]
    score: float = Field(ge=0, le=1)
    source_label: SourceLabel
    runtime: ModelRuntime


class EoObservation(EdgeModel):
    schema_version: Literal["1.0"] = "1.0"
    observation_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    detection_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    observed_at: AwareDatetime
    waterline_pixel: tuple[int, int] | None
    confirmation: Confirmation
    bearing_deg: float | None = Field(default=None, ge=0, lt=360)
    bearing_uncertainty_deg: float | None = Field(default=None, ge=0, le=180)
    range_status: RangeStatus
    range_min_m: float | None = Field(default=None, ge=0)
    range_max_m: float | None = Field(default=None, ge=0)
    calibration_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    geometry_version: str = Field(min_length=1, max_length=40)
    source_label: Literal["DERIVED"]

    @model_validator(mode="after")
    def cross_field_invariants(self) -> "EoObservation":
        if self.confirmation == "OPERATOR_REJECTED":
            if any(value is not None for value in (self.waterline_pixel, self.bearing_deg, self.bearing_uncertainty_deg)):
                raise ValueError("OPERATOR_REJECTED requires null waterline and bearing fields")
            if self.range_status != "RANGE_UNAVAILABLE" or self.range_min_m is not None or self.range_max_m is not None:
                raise ValueError("OPERATOR_REJECTED requires RANGE_UNAVAILABLE and null range bounds")
            return self
        if self.waterline_pixel is None or self.bearing_deg is None or self.bearing_uncertainty_deg is None:
            raise ValueError("confirmed observations require waterline and bearing fields")
        if self.range_status == "INTERVAL_AVAILABLE":
            if self.range_min_m is None or self.range_max_m is None or self.range_min_m > self.range_max_m:
                raise ValueError("INTERVAL_AVAILABLE requires ordered range bounds")
        elif self.range_min_m is not None or self.range_max_m is not None:
            raise ValueError("RANGE_UNAVAILABLE requires null range bounds")
        return self


class AisContext(EdgeModel):
    schema_version: Literal["1.0"] = "1.0"
    context_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    observed_at: AwareDatetime
    health: Literal["USABLE", "DEGRADED", "STALE", "UNAVAILABLE"]
    reported_contact_count: int = Field(ge=0, le=10_000)
    contradiction_codes: tuple[Literal["POSITION_IMPLAUSIBLE", "TIMESTAMP_INCONSISTENT", "REGIONAL_DEGRADATION"], ...] = ()
    source_label: SourceLabel


class EvidenceRef(EdgeModel):
    evidence_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    kind: EvidenceKind
    summary: str = Field(min_length=1, max_length=240)


class FusionAssessment(EdgeModel):
    schema_version: Literal["1.0"] = "1.0"
    assessment_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    run_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    computed_at: AwareDatetime
    verdict: Verdict
    confidence_band: ConfidenceBand
    rf_event_id: str | None = None
    eo_observation_id: str | None = None
    ais_context_id: str | None = None
    time_residual_s: float | None = Field(default=None, ge=0)
    bearing_residual_deg: float | None = Field(default=None, ge=0, le=180)
    positive_evidence: tuple[EvidenceRef, ...]
    contra_evidence: tuple[EvidenceRef, ...]
    ruleset_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class ExplanationDraft(EdgeModel):
    explanation_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    mode: Literal["LOCAL_OLLAMA", "TEMPLATE_ONLY"]
    model_id: str | None = Field(default=None, max_length=120)
    model_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    prompt_version: str = Field(min_length=1, max_length=40)
    summary: str = Field(min_length=1, max_length=800)
    limitations: tuple[str, ...] = ()


class OperatorDecision(EdgeModel):
    decision_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    run_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    action: DecisionAction
    rationale: str = Field(min_length=1, max_length=500)
    decided_at: AwareDatetime


class AlertEnvelope(EdgeModel):
    alert_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    run_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    assessment_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=1_000)
    severity: Literal["MEDIUM", "HIGH"]
    delivery_status: Literal["STORED_ONLY"] = "STORED_ONLY"
    created_at: AwareDatetime


class EvidenceArtifact(EdgeModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class EvidenceManifest(EdgeModel):
    manifest_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    run_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    artifacts: tuple[EvidenceArtifact, ...]
    manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class VerificationResult(EdgeModel):
    run_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,63}$")
    verified: bool
    manifest_sha256: str


def timestamp(value: datetime) -> float:
    return value.timestamp()
