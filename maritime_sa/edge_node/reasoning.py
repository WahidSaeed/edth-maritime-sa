from __future__ import annotations

from .domain import EoObservation, ExplanationDraft, FusionAssessment, ScenarioManifest


def build_explanation(
    assessment: FusionAssessment,
    observation: EoObservation | None,
    manifest: ScenarioManifest,
) -> ExplanationDraft:
    """Produce a bounded explanation without inventing facts or calling a network model."""

    if assessment.verdict == "UNEXPLAINED_CONTACT":
        summary = (
            "RF and operator-confirmed EO evidence are temporally and directionally compatible; "
            "AIS is degraded, so no matching declared contact was established."
        )
    elif assessment.verdict == "MATCH":
        summary = "RF and EO evidence are compatible with a usable AIS context; no unexplained contact is asserted."
    else:
        summary = "The available RF, EO, and AIS evidence is insufficient or contradictory, so the system abstains."
    limitations = [
        "This explanation is a deterministic template; no generative model was used.",
        "The edge node stores an alert but does not dispatch or task an external actor.",
    ]
    if observation is None or observation.range_status == "RANGE_UNAVAILABLE":
        limitations.append("Range is unavailable because the confirmed waterline is too close to the horizon.")
    if manifest.reasoner_mode == "LOCAL_OLLAMA":
        limitations.append("The declared local reasoner was unavailable, so the template fallback was used.")
    return ExplanationDraft(
        explanation_id=f"explanation-{assessment.run_id}",
        mode="TEMPLATE_ONLY",
        prompt_version=manifest.prompt_version,
        summary=summary,
        limitations=tuple(limitations),
    )
