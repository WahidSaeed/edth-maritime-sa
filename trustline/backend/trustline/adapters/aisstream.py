"""Live AIS ingest via aisstream.io (§2.5.1).

Streams real position + static messages for a bounding box, normalizes each one,
and records a golden window to data/golden/<id>.ndjson for deterministic offline
replay (P5/P6). The rest of the stack never calls this directly — it consumes
the recorded NDJSON through replay/golden.py.

    AISSTREAM_API_KEY=... python -m trustline.adapters.aisstream --minutes 30
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from ..config import aoi as _aoi

_URL = "wss://stream.aisstream.io/v0/stream"
_API_KEY_ENV = "AISSTREAM_API_KEY"


def golden_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "data" / "golden"


def aoi_bbox_latlon() -> list[list[list[float]]]:
    poly = _aoi()["aoi_polygon"]
    lons = [p[0] for p in poly]
    lats = [p[1] for p in poly]
    return [[[min(lats), min(lons)], [max(lats), max(lons)]]]


async def stream(api_key: str, *, minutes: float, window_id: str | None = None,
                 bbox: list | None = None, verbose: bool = True) -> Path:
    import websockets

    window_id = window_id or f"odesa-{datetime.now(timezone.utc):%Y%m%dT%H%M}Z"
    out = golden_dir() / f"{window_id}.ndjson"
    out.parent.mkdir(parents=True, exist_ok=True)
    sub = {"APIKey": api_key, "BoundingBoxes": bbox or aoi_bbox_latlon(),
           "FilterMessageTypes": ["PositionReport", "StandardClassBPositionReport",
                                  "ShipStaticData", "ExtendedClassBPositionReport"]}
    deadline = asyncio.get_event_loop().time() + minutes * 60
    n_pos = n_static = 0
    seen: set[int] = set()

    async with websockets.connect(_URL, ping_interval=20, max_size=2 ** 22) as ws:
        await ws.send(json.dumps(sub))
        with out.open("w") as fh:
            while asyncio.get_event_loop().time() < deadline:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=30)
                except asyncio.TimeoutError:
                    continue
                msg = json.loads(raw)
                if msg.get("error"):
                    raise RuntimeError(f"aisstream error: {msg['error']}")
                if msg.get("MessageType") == "SubscriptionConfirmation":
                    continue
                fh.write(json.dumps({"received_at": datetime.now(timezone.utc).isoformat(),
                                     "payload": msg}) + "\n")
                fh.flush()
                mmsi = (msg.get("MetaData") or {}).get("MMSI")
                if mmsi:
                    seen.add(int(mmsi))
                if msg.get("MessageType") == "ShipStaticData":
                    n_static += 1
                else:
                    n_pos += 1

    (out.with_suffix(".meta.json")).write_text(json.dumps(
        {"window_id": window_id, "captured_at": datetime.now(timezone.utc).isoformat(),
         "minutes": minutes, "n_position": n_pos, "n_static": n_static, "n_vessels": len(seen),
         "bbox_latlon": bbox or aoi_bbox_latlon(), "source": "aisstream.io"}, indent=2))
    if verbose:
        print(f"captured {n_pos} pos + {n_static} static from {len(seen)} vessels -> {out}", file=sys.stderr)
    return out


def _main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=15.0)
    ap.add_argument("--window-id", default=None)
    a = ap.parse_args()
    key = os.environ.get(_API_KEY_ENV)
    if not key:
        print(f"set {_API_KEY_ENV}", file=sys.stderr)
        return 2
    asyncio.run(stream(key, minutes=a.minutes, window_id=a.window_id))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
