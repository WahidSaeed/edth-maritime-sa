"""YOLO wrapper — perception only (P1). Cuttable (build order phase 11).

Output is a bounding box, never a judgment. Real detection is out of scope for
this build; the synthetic camera (vision/synthetic.py in tests) provides
ground-truth bearings. If `ultralytics` is installed, `detect_frame` will use it;
otherwise it raises so nothing silently depends on it.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Detection:
    bbox_xywh: tuple[float, float, float, float]
    detector_conf: float


def detect_frame(image) -> list[Detection]:  # pragma: no cover - not built
    raise NotImplementedError(
        "Real YOLO detection is phase 11 and out of scope. Use the synthetic "
        "camera bearing generator. (P1: this would be perception only.)")
