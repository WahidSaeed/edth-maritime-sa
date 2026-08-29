"""Coastal EO/thermal camera geometry and detections.

Build plan Section 4B: "EO/thermal detection -> bearing from pixel
(theta = theta_cam + atan((u - c_x)/f_x)) -> range from horizon depression
angle in the near field -> gate against manifested and AIS tracks ->
unassociated contact = contact of interest."

The detector itself (YOLO/RT-DETR fine-tuned on SMD/SeaShips/SeaDronesSee)
lives in the FastAPI vision service. This module is the normalised output of
that service plus the geometry: pixel -> bearing (trusted), horizon
depression -> range (near field only), and a per-frame visibility metric so
"blind" never reads as "clear" (build plan Section 10, "Absence of
evidence").
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .geodesy import LatLon, destination

EARTH_RADIUS_M = 6_371_008.8


@dataclass(frozen=True, slots=True)
class Camera:
    camera_id: str
    pos: LatLon
    height_m: float                 # optical centre above mean sea level
    bearing_deg: float              # true bearing of the optical axis
    hfov_deg: float
    image_width_px: int
    image_height_px: int
    is_thermal: bool = False

    @property
    def f_x_px(self) -> float:
        return self.image_width_px / (2.0 * math.tan(math.radians(self.hfov_deg) / 2.0))

    @property
    def c_x_px(self) -> float:
        return self.image_width_px / 2.0

    @property
    def c_y_px(self) -> float:
        return self.image_height_px / 2.0

    @property
    def f_y_px(self) -> float:
        return self.f_x_px  # square pixels

    def bearing_of_column(self, u_px: float) -> float:
        """Pixel column -> true bearing. The measurement we actually trust."""

        return (self.bearing_deg + math.degrees(math.atan2(u_px - self.c_x_px, self.f_x_px))) % 360.0

    def bearing_rate_uncertainty_deg_s(self, centroid_px_noise: float, window_s: float) -> float:
        """Propagate centroid noise to a bearing-rate 1-sigma (tech doc)."""

        d_theta = math.degrees(centroid_px_noise / self.f_x_px)
        return math.sqrt(2.0) * d_theta / max(window_s, 1e-6)

    def horizon_dip_deg(self) -> float:
        """Geometric horizon depression angle for this camera height."""

        return math.degrees(math.acos(EARTH_RADIUS_M / (EARTH_RADIUS_M + self.height_m)))

    def range_from_row_m(self, v_px: float) -> float | None:
        """Near-field range from how far the waterline sits below the horizon.

        Only valid when the contact's waterline is *below* the horizon row and
        within a few nm. Returns ``None`` otherwise; the build plan is explicit
        that bearing-only association is preferred and range 'degrades
        gracefully' -- i.e. we would rather return nothing than a bad number.
        """

        dip = math.radians(self.horizon_dip_deg())
        horizon_row = self.c_y_px - self.f_y_px * math.tan(-dip) if False else self.c_y_px
        # depression angle of this row below the optical axis:
        depression = math.atan2(v_px - self.c_y_px, self.f_y_px)
        total_dep = depression  # axis assumed level; camera bearing carries no pitch here
        if total_dep <= dip * 0.15:
            return None
        # flat-earth near-field: range ~ height / tan(depression below horizon)
        below_horizon = total_dep
        rng = self.height_m / math.tan(below_horizon)
        if rng <= 0 or rng > 12_000:
            return None
        return rng


@dataclass(frozen=True, slots=True)
class EoDetection:
    """One detection from the vision service, already tracked frame-to-frame."""

    detection_id: str
    camera_id: str
    t: float
    u_px: float                    # centroid column
    v_px: float                    # centroid row (waterline if available)
    width_px: float
    height_px: float
    score: float
    klass: str = "vessel"          # vessel | small_craft | wake | debris | unknown
    wake_len_px: float | None = None
    visibility: float = 1.0        # 0 = blind (fog/night no-thermal), 1 = clear

    def bearing_deg(self, cam: Camera) -> float:
        return cam.bearing_of_column(self.u_px)

    def to_dict(self) -> dict[str, Any]:
        return {
            "detection_id": self.detection_id,
            "camera_id": self.camera_id,
            "t": self.t,
            "u_px": self.u_px,
            "v_px": self.v_px,
            "score": self.score,
            "klass": self.klass,
            "wake_len_px": self.wake_len_px,
            "visibility": self.visibility,
        }


@dataclass(slots=True)
class EoTrack:
    """A sequence of detections of the same object from one camera."""

    track_id: str
    camera_id: str
    detections: list[EoDetection] = field(default_factory=list)

    def bearings(self, cam: Camera) -> list[tuple[float, float]]:
        return [(d.t, d.bearing_deg(cam)) for d in self.detections]

    def bearing_rate_deg_s(self, cam: Camera) -> float | None:
        b = self.bearings(cam)
        if len(b) < 2:
            return None
        (t0, a0), (t1, a1) = b[0], b[-1]
        if t1 == t0:
            return None
        # unwrap
        da = (a1 - a0 + 180.0) % 360.0 - 180.0
        return da / (t1 - t0)

    def mean_visibility(self) -> float:
        if not self.detections:
            return 0.0
        return sum(d.visibility for d in self.detections) / len(self.detections)

    def has_wake_signature(self) -> bool:
        return any(
            d.klass == "wake" or (d.wake_len_px is not None and d.wake_len_px > 2.0 * max(d.width_px, 1.0))
            for d in self.detections
        )

    def approx_position(self, cam: Camera) -> LatLon | None:
        """Best-effort fix: bearing always, range only if the geometry allows."""

        if not self.detections:
            return None
        d = self.detections[-1]
        brg = d.bearing_deg(cam)
        rng = cam.range_from_row_m(d.v_px)
        if rng is None:
            return None
        return destination(cam.pos, brg, rng)
