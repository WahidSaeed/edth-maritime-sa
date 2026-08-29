"""Live AIS feed — a persistent aisstream.io WebSocket kept in a background
thread, exposing a rolling per-vessel window for the pipeline.

Opt-in (LIVE=1 + AISSTREAM_API_KEY). Everything else runs offline from recorded
windows (P6). Live mode is just replay with t = now (§9.4).
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from ..ingest.normalize import normalize, static_from
from ..models import AisMessage, VesselStatic

_URL = "wss://stream.aisstream.io/v0/stream"
# Gulf of Finland + Estonian coast: dense traffic + an active real GNSS
# interference zone. Override with AIS_BBOX="s_lat,w_lon,n_lat,e_lon".
DEFAULT_BBOX = [[[57.4, 18.5], [60.5, 30.2]]]
WINDOW_MIN = 120


def _bbox() -> list:
    v = os.environ.get("AIS_BBOX")
    if not v:
        return DEFAULT_BBOX
    s, w, n, e = (float(x) for x in v.split(","))
    return [[[s, w], [n, e]]]


class LiveFeed:
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.bbox = _bbox()
        self.window = timedelta(minutes=WINDOW_MIN)
        self._lock = threading.Lock()
        self._pos: dict[int, deque[AisMessage]] = defaultdict(lambda: deque(maxlen=500))
        self._static: dict[int, VesselStatic] = {}
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.connected = False
        self.msg_count = 0
        self.started_at = datetime.now(timezone.utc)
        self.last_msg_at: datetime | None = None

    def start(self) -> "LiveFeed":
        if self._thread and self._thread.is_alive():
            return self
        self._thread = threading.Thread(target=lambda: asyncio.run(self._loop()),
                                        name="ais-live", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    async def _loop(self) -> None:
        import websockets

        while not self._stop.is_set():
            try:
                async with websockets.connect(_URL, ping_interval=20, max_size=2 ** 22) as ws:
                    await ws.send(json.dumps({
                        "APIKey": self.api_key, "BoundingBoxes": self.bbox,
                        "FilterMessageTypes": ["PositionReport", "StandardClassBPositionReport",
                                               "ExtendedClassBPositionReport", "ShipStaticData"]}))
                    self.connected = True
                    async for raw in ws:
                        if self._stop.is_set():
                            break
                        self._ingest(json.loads(raw))
            except Exception:
                self.connected = False
                await asyncio.sleep(3)
        self.connected = False

    def _ingest(self, payload: dict) -> None:
        if payload.get("MessageType") == "SubscriptionConfirmation":
            return
        now = datetime.now(timezone.utc)
        st = static_from(payload)
        if st is not None:
            with self._lock:
                self._static[st.mmsi] = st
        m = normalize(payload, received_at=now, source="live:aisstream",
                      msg_id=f"live:{(payload.get('MetaData') or {}).get('MMSI')}:{now.isoformat()}")
        if m is None or not m.has_position:
            return
        with self._lock:
            self._pos[m.mmsi].append(m)
            self.msg_count += 1
            self.last_msg_at = now

    def snapshot(self):
        now = datetime.now(timezone.utc)
        cutoff = now - self.window
        with self._lock:
            for mmsi in list(self._pos):
                dq = self._pos[mmsi]
                while dq and dq[0].received_at < cutoff:
                    dq.popleft()
                if not dq:
                    del self._pos[mmsi]
            pos = {m: list(dq) for m, dq in self._pos.items()}
            statics = dict(self._static)
        return pos, statics, now

    def status(self) -> dict:
        with self._lock:
            n = len(self._pos)
        return {"connected": self.connected, "msg_count": self.msg_count, "n_vessels": n,
                "bbox": self.bbox, "last_msg_at": self.last_msg_at.isoformat() if self.last_msg_at else None,
                "started_at": self.started_at.isoformat()}


_FEED: LiveFeed | None = None


def get_feed() -> LiveFeed | None:
    return _FEED


def maybe_start() -> LiveFeed | None:
    global _FEED
    if _FEED is not None:
        return _FEED
    key = os.environ.get("AISSTREAM_API_KEY")
    if os.environ.get("LIVE", "").lower() not in ("1", "true", "yes") or not key:
        return None
    _FEED = LiveFeed(key).start()
    return _FEED
