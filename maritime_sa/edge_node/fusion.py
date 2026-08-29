from __future__ import annotations

from datetime import datetime, timezone

from .domain import AisContext, EoObservation, EvidenceRef, FusionAssessment, RfEvent, timestamp

MAX_TIME_RESIDUAL_S = 30.0


def _angular_distance(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _band(confidence: float, observation: EoObservation | None) -> str:
    if confidence >= 0.85 and observation.bearing_uncertainty_deg is not None and observation.bearing_uncertainty_deg <= 3:
        return "HIGH"
    if confidence >= 0.6:
        return "MEDIUM"
    return "LOW"


def fuse_assessment(
    *,
    run_id: str,
    event: RfEvent | None,
    observation: EoObservation | None,
    ais: AisContext | None,
    ruleset_sha256: str,
    computed_at: datetime | None = None,
) -> FusionAssessment:
    now = computed_at or datetime.now(timezone.utc)
    positive: list[EvidenceRef] = []
    contra: list[EvidenceRef] = []
    time_residual: float | None = None
    bearing_residual: float | None = None

    if event is None:
        contra.append(EvidenceRef(evidence_id="limitation-missing-rf", kind="LIMITATION", summary="No RF event is available for correlation."))
    else:
        positive.append(EvidenceRef(evidence_id=f"rf-{event.event_id}", kind="RF", summary="Synthetic RF event with bounded bearing sector."))
    if observation is None or observation.confirmation == "OPERATOR_REJECTED":
        contra.append(EvidenceRef(evidence_id="limitation-missing-eo", kind="LIMITATION", summary="EO evidence was rejected or is unavailable."))
    else:
        positive.append(EvidenceRef(evidence_id=f"eo-{observation.observation_id}", kind="EO", summary="Operator-confirmed vessel-like EO observation."))
        positive.append(EvidenceRef(evidence_id=f"geometry-{observation.observation_id}", kind="GEOMETRY", summary="Bearing derived from the frozen camera calibration."))

    if event is not None and observation is not None and observation.bearing_deg is not None:
        time_residual = abs(timestamp(event.observed_at) - timestamp(observation.observed_at))
        bearing_residual = _angular_distance(event.bearing_center_deg, observation.bearing_deg)
        if time_residual > MAX_TIME_RESIDUAL_S:
            contra.append(EvidenceRef(evidence_id="limitation-time-mismatch", kind="QUALITY", summary="RF and EO observations are outside the allowed time residual."))
        if bearing_residual > event.bearing_half_width_deg + (observation.bearing_uncertainty_deg or 0):
            contra.append(EvidenceRef(evidence_id="limitation-bearing-mismatch", kind="LIMITATION", summary="RF sector and confirmed EO bearing are incompatible."))

    if ais is not None:
        evidence = EvidenceRef(evidence_id=f"ais-{ais.context_id}", kind="AIS_CONTEXT", summary=f"AIS context is explicitly marked {ais.health}.")
        (positive if ais.health == "USABLE" else contra).append(evidence)

    compatible = (
        event is not None
        and observation is not None
        and observation.confirmation != "OPERATOR_REJECTED"
        and observation.bearing_deg is not None
        and time_residual is not None
        and time_residual <= MAX_TIME_RESIDUAL_S
        and bearing_residual is not None
        and bearing_residual <= event.bearing_half_width_deg + (observation.bearing_uncertainty_deg or 0)
    )
    if compatible and ais is not None and ais.health == "USABLE":
        verdict = "MATCH"
    elif compatible and (ais is None or ais.health in {"DEGRADED", "STALE", "UNAVAILABLE"}):
        verdict = "UNEXPLAINED_CONTACT"
    else:
        verdict = "ABSTAIN"
    if verdict == "ABSTAIN" and not contra:
        contra.append(EvidenceRef(evidence_id="limitation-insufficient-evidence", kind="LIMITATION", summary="Required RF/EO correlation evidence is incomplete."))
    confidence = event.confidence if event is not None else 0.0
    return FusionAssessment(
        assessment_id=f"assessment-{run_id}",
        run_id=run_id,
        computed_at=now,
        verdict=verdict,
        confidence_band=_band(confidence, observation) if observation is not None else "LOW",
        rf_event_id=None if event is None else event.event_id,
        eo_observation_id=None if observation is None else observation.observation_id,
        ais_context_id=None if ais is None else ais.context_id,
        time_residual_s=None if time_residual is None else round(time_residual, 3),
        bearing_residual_deg=None if bearing_residual is None else round(bearing_residual, 3),
        positive_evidence=tuple(positive),
        contra_evidence=tuple(contra),
        ruleset_sha256=ruleset_sha256,
    )
