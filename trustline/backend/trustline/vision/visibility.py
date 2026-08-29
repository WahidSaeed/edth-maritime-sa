"""Per-frame visibility metric (§7.5) — mandatory (P4).

A clean "no anomaly" from a blind camera MUST render as BLIND, never TRUSTED.
"""
from __future__ import annotations

from ..enums import Observability


def frame_visibility(laplacian_var: float, mean_luminance: float, horizon_detected: bool,
                     *, lap_ref: float = 200.0) -> float:
    blur = min(1.0, max(0.0, laplacian_var / lap_ref))
    lum = 1.0 if 25.0 <= mean_luminance <= 235.0 else max(0.0, 1.0 - abs(mean_luminance - 130.0) / 130.0)
    hor = 1.0 if horizon_detected else 0.4
    return round(0.5 * blur + 0.3 * lum + 0.2 * hor, 3)


def observability_from_visibility(vis_scores: list[float], *, degraded_below: float = 0.6,
                                  blind_below: float = 0.3) -> Observability:
    if not vis_scores:
        return Observability.BLIND
    median = sorted(vis_scores)[len(vis_scores) // 2]
    if median < blind_below:
        return Observability.BLIND
    if median < degraded_below:
        return Observability.DEGRADED
    return Observability.FULL
