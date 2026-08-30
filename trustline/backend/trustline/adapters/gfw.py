"""Global Fishing Watch API (§2.5.1) — AIS-derived events over the Black Sea.

Free token, register at globalfishingwatch.org/our-apis, set GFW_API_TOKEN.
Gap / loitering / encounter / port-visit events consumed as an INDEPENDENT
CROSS-CHECK on our own gap classifier — never as an input (otherwise we cannot
claim our classifier works). Offline: falls back to a recorded fixture.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime

from .base import Adapter, network_mode, record_mode

_BASE = "https://gateway.api.globalfishingwatch.org/v3"
_TOKEN_ENV = "GFW_API_TOKEN"

EVENT_DATASETS = {
    "gap": "public-global-gaps-events:latest",
    "loitering": "public-global-loitering-events:latest",
    "encounter": "public-global-encounters-events:latest",
    "port_visit": "public-global-port-visits-events:latest",
}


@dataclass(frozen=True)
class GfwEvent:
    event_type: str
    event_id: str
    mmsi: int | None
    start: datetime | None
    end: datetime | None
    lon: float | None
    lat: float | None
    raw: dict

    @property
    def duration_h(self) -> float | None:
        if self.start and self.end:
            return (self.end - self.start).total_seconds() / 3600.0
        return None


class GfwAdapter(Adapter):
    name = "gfw"

    def __init__(self, token: str | None = None) -> None:
        self.token = token or os.environ.get(_TOKEN_ENV)

    def available(self) -> bool:
        return bool(self.token) and network_mode() != "offline"

    def events(self, event_type: str, bbox: tuple[float, float, float, float],
               start: datetime, end: datetime, *, limit: int = 200) -> list[GfwEvent]:
        key = f"{event_type}_{start:%Y%m%d}_{end:%Y%m%d}"
        if self.available():
            payload = self._fetch(event_type, bbox, start, end, limit)
            if network_mode() == "record" or record_mode():
                self.save_fixture(key, payload)
        else:
            try:
                payload = self.load_fixture(key)
            except Exception:
                return []
        entries = payload.get("entries", payload.get("data", []))
        return [_parse(event_type, e) for e in entries]

    def _fetch(self, event_type, bbox, start, end, limit) -> dict:
        geojson = {"type": "Polygon", "coordinates": [[
            [bbox[0], bbox[1]], [bbox[2], bbox[1]], [bbox[2], bbox[3]],
            [bbox[0], bbox[3]], [bbox[0], bbox[1]]]]}
        q = urllib.parse.urlencode({"datasets[0]": EVENT_DATASETS[event_type],
                                    "start-date": start.strftime("%Y-%m-%d"),
                                    "end-date": end.strftime("%Y-%m-%d"),
                                    "limit": limit, "offset": 0})
        req = urllib.request.Request(f"{_BASE}/events?{q}",
                                     data=json.dumps({"geometry": geojson}).encode(),
                                     headers={"Authorization": f"Bearer {self.token}",
                                              "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310
            return json.loads(r.read())


def _parse(event_type: str, e: dict) -> GfwEvent:
    pos = e.get("position") or {}
    vessel = e.get("vessel") or {}
    return GfwEvent(event_type, str(e.get("id", "")),
                    _int(vessel.get("ssvid") or vessel.get("mmsi")),
                    _dt(e.get("start")), _dt(e.get("end")), pos.get("lon"), pos.get("lat"), e)


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _dt(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
