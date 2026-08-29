"""Global Fishing Watch v3: archived AIS-derived events over the basin.

Build plan Section 2 calls this a "big time-saver": "Ships you don't have to
compute yourself: AIS gap events, loitering events, encounters (STS), port
visits. Covers the Black Sea." A free token from
https://globalfishingwatch.org/our-apis/ unlocks it.

These are *derived* events, not raw positions, and that is exactly why they
belong on the archive side. Each one lines up with a detector this system
already runs, so it functions as an independent second opinion computed by
somebody else from a wider AIS corpus than a terrestrial receiver can hear:

  ``encounter``   -> the STS detector (two hulls alongside outside an anchorage)
  ``gap``         -> ``TrackEngine`` gap classification (AIS off, then back)
  ``loitering``   -> the loitering / rendezvous behaviours
  ``port_visit``  -> the gap-then-reappear geometry check against occupied ports

They are attached to contacts as corroboration and carried into the evidence
ledger's provenance, never as a score of their own: GFW's own model made
them, and a rule-based ledger should not silently inherit somebody else's
classifier as if it were an observation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..geodesy import LatLon
from .base import SourceReport, SourceUnavailable, Window, api_key, http_post, raw_ref

SOURCE = "gfw"
BASE = "https://gateway.api.globalfishingwatch.org/v3"
EVENTS_URL = f"{BASE}/events"

# dataset id -> the kind we normalise it to
DATASETS = {
    "public-global-encounters-events:latest": "encounter",
    "public-global-loitering-events:latest": "loitering",
    "public-global-gaps-events:latest": "gap",
    "public-global-port-visits-events:latest": "port_visit",
}


@dataclass(frozen=True, slots=True)
class DerivedEvent:
    """One AIS-derived event, normalised out of the GFW event shape."""

    event_id: str
    kind: str                      # encounter | loitering | gap | port_visit
    t_start: float
    t_end: float
    pos: LatLon | None
    mmsi: int | None
    vessel_name: str | None
    counterpart_mmsi: int | None   # the other hull, for encounters
    detail: str
    raw_ref: str

    @property
    def duration_s(self) -> float:
        return max(0.0, self.t_end - self.t_start)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "kind": self.kind,
            "t_start": self.t_start,
            "t_end": self.t_end,
            "lat": None if self.pos is None else self.pos.lat,
            "lon": None if self.pos is None else self.pos.lon,
            "mmsi": self.mmsi,
            "vessel_name": self.vessel_name,
            "counterpart_mmsi": self.counterpart_mmsi,
            "duration_s": self.duration_s,
            "detail": self.detail,
            "raw_ref": self.raw_ref,
        }

    def note(self) -> str:
        """One line for a contact's evidence notes."""

        hours = self.duration_s / 3600.0
        return f"GFW {self.kind} event {self.event_id[:12]} ({hours:.1f} h): {self.detail}"


def _epoch(value: Any) -> float | None:
    if value in (None, ""):
        return None
    text = str(value).replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _int_or_none(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _normalise(entry: dict[str, Any], kind: str) -> DerivedEvent | None:
    t0 = _epoch(entry.get("start"))
    t1 = _epoch(entry.get("end")) or t0
    if t0 is None:
        return None

    pos_raw = entry.get("position") or {}
    lat, lon = pos_raw.get("lat"), pos_raw.get("lon")
    pos = LatLon(float(lat), float(lon)) if lat is not None and lon is not None else None

    vessel = entry.get("vessel") or {}
    mmsi = _int_or_none(vessel.get("ssvid"))
    name = (vessel.get("name") or "").strip() or None

    # Encounters carry the second hull under the event-type payload.
    payload = entry.get(kind) or entry.get("encounter") or {}
    other = payload.get("vessel") or {}
    counterpart = _int_or_none(other.get("ssvid"))

    detail_bits = []
    if kind == "encounter" and other.get("name"):
        detail_bits.append(f"alongside {other['name']}")
    if kind == "port_visit":
        anchorage = payload.get("startAnchorage") or payload.get("intermediateAnchorage") or {}
        if anchorage.get("name"):
            detail_bits.append(f"port {anchorage['name']} ({anchorage.get('flag', '?')})")
    if kind == "gap":
        if payload.get("distanceKm") is not None:
            detail_bits.append(f"{float(payload['distanceKm']):.0f} km across the gap")
        if payload.get("positionsPerDayOff") is not None:
            detail_bits.append(f"{payload['positionsPerDayOff']} pos/day before going dark")
    if not detail_bits:
        detail_bits.append(entry.get("type") or kind)

    eid = str(entry.get("id") or f"{kind}-{int(t0)}-{mmsi}")
    return DerivedEvent(
        event_id=eid,
        kind=kind,
        t_start=t0,
        t_end=t1 if t1 is not None else t0,
        pos=pos,
        mmsi=mmsi,
        vessel_name=name,
        counterpart_mmsi=counterpart,
        detail="; ".join(detail_bits),
        raw_ref=raw_ref(SOURCE, kind, eid),
    )


def _bbox_geojson(bbox: tuple[float, float, float, float]) -> dict[str, Any]:
    lat0, lon0, lat1, lon1 = bbox
    return {
        "type": "Polygon",
        "coordinates": [[[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]],
    }


def fetch(window: Window, *, limit: int = 500) -> tuple[list[DerivedEvent], SourceReport]:
    """Pull every supported event type in the AOI for the window.

    Archived windows are cached; a live window is passed straight through,
    though GFW's pipeline lags real time by hours to days -- so a "live"
    request here is really "the most recent archive", and the report says so.
    """

    token = api_key("GFW_API_TOKEN", SOURCE)
    headers = {"Authorization": f"Bearer {token}"}
    geometry = _bbox_geojson(window.bbox)
    start = datetime.fromtimestamp(window.t0, tz=timezone.utc).strftime("%Y-%m-%d")
    end = datetime.fromtimestamp(window.t1, tz=timezone.utc).strftime("%Y-%m-%d")

    events: list[DerivedEvent] = []
    got: list[str] = []
    errors: list[str] = []

    for dataset, kind in DATASETS.items():
        body = {
            "datasets": [dataset],
            "startDate": start,
            "endDate": end,
            "geometry": geometry,
        }
        try:
            payload = http_post(
                SOURCE, EVENTS_URL, json_body=body,
                params={"limit": limit, "offset": 0},
                headers=headers, cache=not window.is_live,
            )
        except SourceUnavailable as exc:
            errors.append(f"{kind}: {exc.reason}")
            continue

        entries = payload.get("entries") or payload.get("data") or []
        n_before = len(events)
        for entry in entries:
            ev = _normalise(entry, kind)
            if ev is not None:
                events.append(ev)
        got.append(f"{kind}={len(events) - n_before}")

    if not got:
        raise SourceUnavailable(SOURCE, "; ".join(errors) or "no event datasets returned")

    events.sort(key=lambda e: e.t_start)
    lag_note = " (GFW lags real time by hours-to-days)" if window.is_live else ""
    return events, SourceReport(
        source=SOURCE,
        layer="derived_events",
        mode="archive",
        ok=bool(events),
        detail=(f"{len(events)} events {start}..{end}: " + ", ".join(got) + lag_note
                + (f"; failed {len(errors)}" if errors else "")),
        records=len(events),
        endpoint=EVENTS_URL,
    )
