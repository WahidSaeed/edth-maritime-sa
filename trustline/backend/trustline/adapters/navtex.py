"""NAVTEX / navigational-warning ingest (§2.5.3, §10 L1).

Unstructured warning text -> validated geofence. The parsing itself is the
bounded-LLM L1 target and lives in featherless.py (with a regex fallback); this
adapter just supplies the raw text (fixture-backed offline).
"""
from __future__ import annotations

from .base import Adapter


class NavtexAdapter(Adapter):
    name = "navtex"

    def recent_warnings(self, area: str = "NAVAREA_III") -> list[str]:
        try:
            return self.load_fixture(area).get("messages", [])
        except Exception:
            return []
