"""Offline RF/optical edge-node assessment flow.

This package is intentionally separate from ``maritime_sa.pipeline``. The
existing package ranks maritime contacts; this package owns the bounded,
human-reviewed RF/EO run lifecycle.
"""

from .domain import AisContext, EoDetection, EoObservation, FusionAssessment, RfEvent

__all__ = [
    "AisContext",
    "EoDetection",
    "EoObservation",
    "FusionAssessment",
    "RfEvent",
]
