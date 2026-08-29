from datetime import datetime, timezone

import pytest

from maritime_sa.edge_node.domain import (
    AisContext,
    EoDetection,
    FusionAssessment,
    RfEvent,
)
from maritime_sa.edge_node.fusion import fuse_assessment
from maritime_sa.edge_node.geometry import CameraCalibration, solve_geometry


def _event(*, second: int = 0, bearing: float = 90.0) -> RfEvent:
    return RfEvent(
        event_id="rf-event-001",
        observed_at=datetime(2026, 8, 29, 10, 0, second, tzinfo=timezone.utc),
        band_label="maritime-vhf",
        bearing_center_deg=bearing,
        bearing_half_width_deg=8.0,
        confidence=0.9,
        generator_version="synthetic-rf-v1",
        seed=7,
        source_label="SIMULATED",
    )


def _detection() -> EoDetection:
    return EoDetection(
        detection_id="eo-det-001",
        frame_id="frame-001",
        observed_at=datetime(2026, 8, 29, 10, 0, 2, tzinfo=timezone.utc),
        bbox_pixels=(880, 440, 80, 40),
        class_label="VESSEL_LIKE",
        score=0.91,
        source_label="SIMULATED",
        runtime="REPLAYED_MODEL_OUTPUT",
    )


def _observation(calibration: CameraCalibration):
    return solve_geometry(
        calibration,
        detection=_detection(),
        waterline_pixel=(920, 470),
        confirmation="OPERATOR_CONFIRMED",
    )


def _calibration() -> CameraCalibration:
    return CameraCalibration(
        camera_id="cam-001",
        image_width_px=1920,
        image_height_px=1080,
        focal_x_px=2640.0,
        focal_y_px=2640.0,
        principal_x_px=960.0,
        principal_y_px=540.0,
        camera_bearing_deg=90.0,
        camera_height_m=18.0,
        bearing_uncertainty_deg=1.5,
        calibration_sha256="a" * 64,
    )


def test_degraded_ais_with_compatible_rf_and_eo_produces_unexplained_contact():
    calibration = _calibration()
    assessment = fuse_assessment(
        run_id="run-001",
        event=_event(),
        observation=_observation(calibration),
        ais=AisContext(
            context_id="ais-context-001",
            observed_at=_event().observed_at,
            health="DEGRADED",
            reported_contact_count=0,
            source_label="SIMULATED",
        ),
        ruleset_sha256="b" * 64,
    )

    assert isinstance(assessment, FusionAssessment)
    assert assessment.verdict == "UNEXPLAINED_CONTACT"
    assert assessment.rf_event_id == "rf-event-001"
    assert assessment.eo_observation_id is not None
    assert {item.kind for item in assessment.positive_evidence} == {"RF", "EO", "GEOMETRY"}


def test_usable_ais_produces_match_without_an_unexplained_contact():
    calibration = _calibration()
    assessment = fuse_assessment(
        run_id="run-001",
        event=_event(),
        observation=_observation(calibration),
        ais=AisContext(
            context_id="ais-context-001",
            observed_at=_event().observed_at,
            health="USABLE",
            reported_contact_count=1,
            source_label="SIMULATED",
        ),
        ruleset_sha256="b" * 64,
    )

    assert assessment.verdict == "MATCH"


def test_incompatible_bearing_fails_closed_to_abstain():
    calibration = _calibration()
    assessment = fuse_assessment(
        run_id="run-001",
        event=_event(bearing=180.0),
        observation=_observation(calibration),
        ais=AisContext(
            context_id="ais-context-001",
            observed_at=_event().observed_at,
            health="DEGRADED",
            reported_contact_count=0,
            source_label="SIMULATED",
        ),
        ruleset_sha256="b" * 64,
    )

    assert assessment.verdict == "ABSTAIN"
    assert any(item.kind == "LIMITATION" for item in assessment.contra_evidence)


def test_near_horizon_keeps_bearing_but_withholds_range():
    result = solve_geometry(
        _calibration(),
        detection=_detection(),
        waterline_pixel=(960, 544),
        confirmation="OPERATOR_MOVED",
    )

    assert result.bearing_deg is not None
    assert result.range_status == "RANGE_UNAVAILABLE"
    assert result.range_min_m is None
    assert result.range_max_m is None


def test_operator_rejection_produces_no_coordinates():
    result = solve_geometry(
        _calibration(),
        detection=_detection(),
        waterline_pixel=None,
        confirmation="OPERATOR_REJECTED",
    )

    assert result.bearing_deg is None
    assert result.waterline_pixel is None
    assert result.range_status == "RANGE_UNAVAILABLE"


def test_invalid_confirmation_is_rejected():
    with pytest.raises(ValueError):
        solve_geometry(
            _calibration(),
            detection=_detection(),
            waterline_pixel=(920, 470),
            confirmation="OPERATOR_REJECTED",
        )
