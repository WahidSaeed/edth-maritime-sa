"""Synthetic transit manifest (§4.1 transit_manifest, §1.1 item 2).

The cooperative-track source. A declared vessel going quiet inside its own
corridor is *evidence* (T4a), not inference. Loaded from config/manifest.yaml;
provenance is always synthetic — never presented as the real caravan plan.
"""
from __future__ import annotations

from datetime import datetime

from ..config import config_dir
from ..models import ManifestEntry

import yaml


def load_manifest() -> list[ManifestEntry]:
    raw = yaml.safe_load((config_dir() / "manifest.yaml").read_text()) or {}
    corridor = raw.get("corridor_id", "unknown")
    out: list[ManifestEntry] = []
    for d in raw.get("declarations", []):
        out.append(ManifestEntry(
            mmsi=int(d["mmsi"]),
            vessel_name=d.get("vessel_name"),
            declared_from=_dt(d["declared_from"]),
            declared_until=_dt(d["declared_until"]),
            corridor_id=corridor,
            direction=d.get("direction", "OUTBOUND"),
            port=d.get("port"),
        ))
    return out


def _dt(v) -> datetime:
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


class Manifest:
    def __init__(self, entries: list[ManifestEntry] | None = None):
        self.entries = entries if entries is not None else load_manifest()

    def active_for(self, mmsi: int, at: datetime) -> ManifestEntry | None:
        for e in self.entries:
            if e.mmsi == mmsi and e.covers(at):
                return e
        return None

    def active_at(self, at: datetime) -> list[ManifestEntry]:
        return [e for e in self.entries if e.covers(at)]
