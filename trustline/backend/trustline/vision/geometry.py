"""Pixel -> true bearing (§7.1). Bearing only — range from horizon depression is
deliberately not trusted for verdicts."""
from __future__ import annotations

import math
from dataclasses import dataclass

from ..geo import normalize360


@dataclass(frozen=True)
class CameraSite:
    id: str
    lat: float
    lon: float
    height_amsl_m: float
    boresight_deg: float
    hfov_deg: float
    image_width_px: int
    image_height_px: int
    sigma_calib_deg: float

    @property
    def lonlat(self) -> tuple[float, float]:
        return (self.lon, self.lat)

    @property
    def f_x(self) -> float:
        return (self.image_width_px / 2.0) / math.tan(math.radians(self.hfov_deg / 2.0))

    @property
    def c_x(self) -> float:
        return self.image_width_px / 2.0

    def bearing_of_pixel(self, u: float) -> float:
        return normalize360(self.boresight_deg + math.degrees(math.atan2(u - self.c_x, self.f_x)))

    def bearing_sigma(self, bbox_width_px: float) -> float:
        return math.sqrt(self.sigma_calib_deg ** 2 + math.degrees((bbox_width_px / 2.0) / self.f_x) ** 2)


def load_cameras(aoi_cfg: dict) -> dict[str, CameraSite]:
    return {c["id"]: CameraSite(**c) for c in aoi_cfg.get("cameras", [])}
