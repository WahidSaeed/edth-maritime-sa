"""Live AIS from ``aisstream.io`` (build plan Section 2: primary live feed).

A free key gets you a global WebSocket you can bbox-filter. We subscribe to
the Black Sea box, run for the requested window, and normalise into the
:mod:`maritime_sa.ais` shapes the rest of the pipeline already consumes.

Two things this connector is deliberate about:

* **The UTC-second field survives.** ``PositionReport.Timestamp`` is the AIS
  message 1/2/3 second-of-UTC, where 60-63 are the EPFS confessions the
  causal table in the tech doc turns into exculpatory evidence. Most AIS
  wrappers throw it away as "just a timestamp". Losing it would silently
  break spoof/jam discrimination, so it is mapped through explicitly, along
  with the position-accuracy and RAIM bits.
* **Sparse coverage is not signal.** Black Sea terrestrial receiver coverage
  is thin and wartime AIS use is discretionary; the build plan says to treat
  gaps as normal. This connector reports how much it heard so the gap
  classifier and the scene's coverage function can be honest about it.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from ..ais import AisFeed, AisPositionReport, AisStaticReport
from .base import SourceReport, SourceUnavailable, Window, api_key, raw_ref

ENDPOINT = "wss://stream.aisstream.io/v0/stream"
SOURCE = "aisstream"

# Message types we care about. Position reports carry the GNSS-trouble
# fields; static reports carry identity and hull dimensions (the
# jamming-immune "declared vs observed dimensions" indicator).
_POSITION_TYPES = ("PositionReport", "StandardClassBPositionReport",
                   "ExtendedClassBPositionReport")
_STATIC_TYPES = ("ShipStaticData", "StaticDataReport")


def _subscription(key: str, bbox: tuple[float, float, float, float]) -> str:
    lat0, lon0, lat1, lon1 = bbox
    return json.dumps(
        {
            "APIKey": key,
            "BoundingBoxes": [[[lat0, lon0], [lat1, lon1]]],
            "FilterMessageTypes": list(_POSITION_TYPES + _STATIC_TYPES),
        }
    )


def _as_epoch(meta: dict[str, Any]) -> float:
    """Reception time from the stream metadata, falling back to now.

    ``time_utc`` looks like ``2026-08-29 06:31:02.123456789 +0000 UTC``,
    which is Go's format and not ISO-8601, so parse it defensively.
    """

    raw = str(meta.get("time_utc") or "").strip()
    if raw:
        head = raw.split(".")[0].split(" +")[0].replace("T", " ")
        try:
            import datetime as _dt

            dt = _dt.datetime.strptime(head, "%Y-%m-%d %H:%M:%S")
            return dt.replace(tzinfo=_dt.timezone.utc).timestamp()
        except ValueError:
            pass
    return time.time()


def _norm_position(body: dict[str, Any], meta: dict[str, Any]) -> AisPositionReport | None:
    mmsi = meta.get("MMSI") or body.get("UserID")
    lat = body.get("Latitude", meta.get("latitude"))
    lon = body.get("Longitude", meta.get("longitude"))
    if mmsi is None or lat is None or lon is None:
        return None
    t = _as_epoch(meta)

    # AIS encodes "no data" as sentinels; map them to None rather than
    # letting 511.0 heading or 102.3 SOG reach the kinematics.
    sog = body.get("Sog")
    cog = body.get("Cog")
    hdg = body.get("TrueHeading")
    rot = body.get("RateOfTurn")
    sog = None if sog is None or sog >= 102.3 else float(sog)
    cog = None if cog is None or cog >= 360.0 else float(cog)
    hdg = None if hdg is None or hdg >= 511 else float(hdg)
    rot = None if rot in (None, -128, 128) else float(rot)

    return AisPositionReport(
        mmsi=int(mmsi),
        t=t,
        lat=float(lat),
        lon=float(lon),
        sog_kn=sog,
        cog_deg=cog,
        heading_deg=hdg,
        rot_deg_min=rot,
        nav_status=body.get("NavigationalStatus"),
        # the EPFS confession -- 60..63 mean the receiver is in trouble
        utc_second=body.get("Timestamp"),
        position_accuracy=body.get("PositionAccuracy"),
        raim=body.get("Raim"),
        receiver_id=SOURCE,
        raw_ref=raw_ref(SOURCE, int(mmsi), int(t)),
    )


def _norm_static(body: dict[str, Any], meta: dict[str, Any]) -> AisStaticReport | None:
    mmsi = meta.get("MMSI") or body.get("UserID")
    if mmsi is None:
        return None
    dim = body.get("Dimension") or {}
    imo = body.get("ImoNumber")
    name = (body.get("Name") or meta.get("ShipName") or "").strip() or None
    return AisStaticReport(
        mmsi=int(mmsi),
        t=_as_epoch(meta),
        imo=int(imo) if imo else None,
        name=name,
        callsign=(body.get("CallSign") or "").strip() or None,
        ship_type=body.get("Type"),
        to_bow_m=dim.get("A"),
        to_stern_m=dim.get("B"),
        to_port_m=dim.get("C"),
        to_starboard_m=dim.get("D"),
        destination=(body.get("Destination") or "").strip() or None,
        draught_m=body.get("MaximumStaticDraught"),
    )


async def _collect(key: str, window: Window, max_messages: int) -> AisFeed:
    try:
        import websockets
    except ImportError as exc:   # pragma: no cover - depends on install extra
        raise SourceUnavailable(SOURCE, "websockets not installed (pip install 'maritime-sa[live]')") from exc

    positions: list[AisPositionReport] = []
    statics: list[AisStaticReport] = []
    deadline = time.time() + max(window.duration_s, 1.0)

    try:
        async with websockets.connect(ENDPOINT, open_timeout=20, close_timeout=5) as ws:
            await ws.send(_subscription(key, window.bbox))
            while time.time() < deadline and len(positions) + len(statics) < max_messages:
                remaining = deadline - time.time()
                if remaining <= 0:
                    break
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
                except asyncio.TimeoutError:
                    break
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                # aisstream reports auth failures as a plain text frame
                if isinstance(msg, str) or "MessageType" not in msg:
                    raise SourceUnavailable(SOURCE, f"stream refused: {str(raw)[:160]}")
                kind = msg.get("MessageType")
                meta = msg.get("MetaData") or {}
                body = (msg.get("Message") or {}).get(kind) or {}
                if kind in _POSITION_TYPES:
                    rec = _norm_position(body, meta)
                    if rec is not None and window.clip(rec.lat, rec.lon):
                        positions.append(rec)
                elif kind in _STATIC_TYPES:
                    rec_s = _norm_static(body, meta)
                    if rec_s is not None:
                        statics.append(rec_s)
    except SourceUnavailable:
        raise
    except Exception as exc:
        raise SourceUnavailable(SOURCE, f"stream error: {type(exc).__name__}: {exc}") from exc

    return AisFeed(positions=positions, statics=statics)


def fetch(window: Window, *, max_messages: int = 20000) -> tuple[AisFeed, SourceReport]:
    """Listen on the live stream for ``window.duration_s`` seconds.

    Only meaningful for a live window -- aisstream has no history endpoint,
    so an archived window must come from the replay store
    (:mod:`maritime_sa.sources.ais_store`) instead.
    """

    if not window.is_live:
        raise SourceUnavailable(SOURCE, "no history endpoint; use the replay store for archived windows")

    key = api_key("AISSTREAM_API_KEY", SOURCE)
    feed = asyncio.run(_collect(key, window, max_messages))
    n = len(feed.positions)
    report = SourceReport(
        source=SOURCE,
        layer="ais",
        mode="live",
        ok=n > 0,
        detail=(
            f"{n} position + {len(feed.statics)} static reports from "
            f"{len({p.mmsi for p in feed.positions})} MMSIs over "
            f"{int(window.duration_s)}s"
            if n
            else "connected but heard nothing in the window (thin terrestrial coverage)"
        ),
        records=n + len(feed.statics),
        endpoint=ENDPOINT,
    )
    return feed, report
