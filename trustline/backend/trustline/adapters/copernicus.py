"""Copernicus Marine Service — currents for drift discrimination (§2.5.3).

Stub for this build. Wire the adapter, use later. Returns None so no module
silently depends on it.
"""
from __future__ import annotations

from datetime import datetime

from .base import Adapter


class CopernicusAdapter(Adapter):
    name = "copernicus"

    def current_at(self, point: tuple[float, float], at: datetime):  # pragma: no cover
        return None  # (u, v) m/s when implemented
