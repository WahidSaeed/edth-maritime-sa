from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .domain import EoDetection, EoObservation


class CameraCalibration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    camera_id: str = Field(min_length=1, max_length=80)
    image_width_px: int = Field(gt=0, le=16_000)
    image_height_px: int = Field(gt=0, le=16_000)
    focal_x_px: float = Field(gt=0)
    focal_y_px: float = Field(gt=0)
    principal_x_px: float = Field(ge=0)
    principal_y_px: float = Field(ge=0)
    camera_bearing_deg: float = Field(ge=0, lt=360)
    camera_height_m: float = Field(gt=0, le=1_000)
    bearing_uncertainty_deg: float = Field(ge=0, le=180)
    calibration_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


def _wrap_bearing(value: float) -> float:
    return value % 360.0


def solve_geometry(
    calibration: CameraCalibration,
    *,
    detection: EoDetection,
    waterline_pixel: tuple[int, int] | None,
    confirmation: Literal["OPERATOR_CONFIRMED", "OPERATOR_MOVED", "OPERATOR_REJECTED"],
) -> EoObservation:
    if confirmation not in {"OPERATOR_CONFIRMED", "OPERATOR_MOVED", "OPERATOR_REJECTED"}:
        raise ValueError("unsupported operator confirmation")
    if confirmation == "OPERATOR_REJECTED" and waterline_pixel is not None:
        raise ValueError("rejected observations cannot include a waterline pixel")
    if confirmation != "OPERATOR_REJECTED" and waterline_pixel is None:
        raise ValueError("confirmed observations require a waterline pixel")
    if confirmation == "OPERATOR_REJECTED":
        return EoObservation(
            observation_id=f"observation-{detection.detection_id}",
            detection_id=detection.detection_id,
            observed_at=detection.observed_at,
            waterline_pixel=None,
            confirmation=confirmation,
            range_status="RANGE_UNAVAILABLE",
            calibration_sha256=calibration.calibration_sha256,
            geometry_version="pinhole-level-axis-v1",
            source_label="DERIVED",
        )
    if waterline_pixel is None:
        raise ValueError("confirmed observation requires waterline_pixel")
    u_px, v_px = waterline_pixel
    if not (0 <= u_px < calibration.image_width_px and 0 <= v_px < calibration.image_height_px):
        raise ValueError("waterline_pixel outside image bounds")

    bearing = _wrap_bearing(
        calibration.camera_bearing_deg
        + math.degrees(math.atan2(u_px - calibration.principal_x_px, calibration.focal_x_px))
    )
    uncertainty = min(180.0, calibration.bearing_uncertainty_deg + math.degrees(1.0 / calibration.focal_x_px))
    depression = math.atan2(v_px - calibration.principal_y_px, calibration.focal_y_px)
    horizon_dip = math.sqrt(2.0 * calibration.camera_height_m / 6_371_008.8)
    if depression <= horizon_dip * 1.25:
        range_status = "RANGE_UNAVAILABLE"
        range_min = range_max = None
    else:
        range_m = calibration.camera_height_m / math.tan(depression)
        if range_m <= 0 or range_m > 12_000:
            range_status = "RANGE_UNAVAILABLE"
            range_min = range_max = None
        else:
            range_status = "INTERVAL_AVAILABLE"
            range_min = round(range_m * 0.8, 2)
            range_max = round(range_m * 1.2, 2)
    return EoObservation(
        observation_id=f"observation-{detection.detection_id}",
        detection_id=detection.detection_id,
        observed_at=detection.observed_at,
        waterline_pixel=waterline_pixel,
        confirmation=confirmation,
        bearing_deg=round(bearing, 6),
        bearing_uncertainty_deg=round(uncertainty, 6),
        range_status=range_status,
        range_min_m=range_min,
        range_max_m=range_max,
        calibration_sha256=calibration.calibration_sha256,
        geometry_version="pinhole-level-axis-v1",
        source_label="DERIVED",
    )
