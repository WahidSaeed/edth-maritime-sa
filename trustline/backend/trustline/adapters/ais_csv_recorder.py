"""Long-running live AIS capture from aisstream.io -> CSV (§2.5.1, §2.5.6).

Writes NOAA Marine Cadastre-compatible columns, so anything captured here can be
sliced into a golden window by the same code path as the historical data and
replayed offline (P5/P6):

    MMSI,BaseDateTime,LAT,LON,SOG,COG,Heading,VesselName,IMO,CallSign,
    VesselType,Status,Length,Width

Run it detached; it reconnects on drop and rotates a file per hour:

    AISSTREAM_API_KEY=... python -m trustline.adapters.ais_csv_recorder \
        --hours 12 --out data/live

Coverage note: aisstream is terrestrial-receiver fed and the free tier is
sampled. Black Sea coverage is close to zero — that is data about coverage, not
a bug, and it is what feeds the §5.3 coverage model. Capture a wide box and
filter to an AOI afterwards with `slice_to_golden()`.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import signal
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

_URL = "wss://stream.aisstream.io/v0/stream"
_API_KEY_ENV = "AISSTREAM_API_KEY"

COLUMNS = ["MMSI", "BaseDateTime", "LAT", "LON", "SOG", "COG", "Heading",
           "VesselName", "IMO", "CallSign", "VesselType", "Status", "Length", "Width"]

# Europe + Mediterranean + Black Sea + Baltic. Wide on purpose: the free tier is
# sampled, so a narrow box yields almost nothing. Override with AIS_BBOX.
DEFAULT_BBOX = [[[30.0, -15.0], [66.0, 45.0]]]

_POS_TYPES = {"PositionReport", "StandardClassBPositionReport", "ExtendedClassBPositionReport"}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _bbox() -> list:
    v = os.environ.get("AIS_BBOX")
    if not v:
        return DEFAULT_BBOX
    s, w, n, e = (float(x) for x in v.split(","))
    return [[[s, w], [n, e]]]


def _f(v):
    try:
        return round(float(v), 6)
    except (TypeError, ValueError):
        return None


def _i(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


class CsvRecorder:
    """Rotates one CSV per hour and keeps a sidecar status file for monitoring."""

    def __init__(self, out_dir: Path, prefix: str = "ais"):
        self.out_dir = out_dir
        self.prefix = prefix
        out_dir.mkdir(parents=True, exist_ok=True)
        self._hour: str | None = None
        self._fh = None
        self._w: csv.writer | None = None
        self.rows = 0
        self.statics = 0
        self.reconnects = 0
        self.mmsi: set[int] = set()
        self.started = datetime.now(timezone.utc)
        # static data arrives on its own (~6 min) cadence; cache it so every
        # position row can carry name/type/dimensions
        self._static: dict[int, dict] = {}

    def _roll(self, at: datetime) -> None:
        hour = at.strftime("%Y%m%d_%H")
        if hour == self._hour:
            return
        if self._fh:
            self._fh.close()
        self._hour = hour
        path = self.out_dir / f"{self.prefix}_{hour}.csv"
        new = not path.exists()
        self._fh = path.open("a", newline="")
        self._w = csv.writer(self._fh)
        if new:
            self._w.writerow(COLUMNS)
        self.current = path

    def note_static(self, payload: dict) -> None:
        body = (payload.get("Message") or {}).get("ShipStaticData") or {}
        meta = payload.get("MetaData") or {}
        mmsi = _i(meta.get("MMSI") or body.get("UserID"))
        if mmsi is None:
            return
        dim = body.get("Dimension") or {}
        a, b = _i(dim.get("A")) or 0, _i(dim.get("B")) or 0
        c, d = _i(dim.get("C")) or 0, _i(dim.get("D")) or 0
        self._static[mmsi] = {
            "VesselName": (body.get("Name") or "").strip(),
            "IMO": _i(body.get("ImoNumber")) or "",
            "CallSign": (body.get("CallSign") or "").strip(),
            "VesselType": _i(body.get("Type")) or "",
            "Length": (a + b) or "",
            "Width": (c + d) or "",
        }
        self.statics += 1

    def write_position(self, payload: dict) -> None:
        meta = payload.get("MetaData") or {}
        body = payload.get("Message") or {}
        for k in _POS_TYPES:
            if k in body:
                body = body[k]
                break
        mmsi = _i(meta.get("MMSI") or body.get("UserID"))
        lat, lon = _f(body.get("Latitude")), _f(body.get("Longitude"))
        if mmsi is None or lat is None or lon is None:
            return
        if abs(lat) > 90 or abs(lon) > 180:      # AIS sentinels 91 / 181
            return
        now = datetime.now(timezone.utc)
        self._roll(now)
        st = self._static.get(mmsi, {})
        ts = meta.get("time_utc") or now.isoformat()
        self._w.writerow([
            mmsi, str(ts)[:19].replace(" ", "T"), lat, lon,
            _f(body.get("Sog")), _f(body.get("Cog")), _i(body.get("TrueHeading")),
            st.get("VesselName", (meta.get("ShipName") or "").strip()),
            st.get("IMO", ""), st.get("CallSign", ""), st.get("VesselType", ""),
            _i(body.get("NavigationalStatus")), st.get("Length", ""), st.get("Width", ""),
        ])
        self.rows += 1
        self.mmsi.add(mmsi)

    def flush(self) -> None:
        if self._fh:
            self._fh.flush()
        (self.out_dir / "_status.json").write_text(json.dumps(self.status(), indent=2))

    def status(self) -> dict:
        secs = (datetime.now(timezone.utc) - self.started).total_seconds()
        return {"started": self.started.isoformat(),
                "updated": datetime.now(timezone.utc).isoformat(),
                "elapsed_s": round(secs),
                "rows": self.rows, "unique_mmsi": len(self.mmsi),
                "static_msgs": self.statics, "reconnects": self.reconnects,
                "rows_per_s": round(self.rows / secs, 2) if secs > 1 else None,
                "current_file": str(getattr(self, "current", "")),
                "source": "aisstream.io", "schema": "noaa_marine_cadastre_compatible"}

    def close(self) -> None:
        self.flush()
        if self._fh:
            self._fh.close()


async def record(api_key: str, out_dir: Path, hours: float, bbox: list | None = None) -> Path:
    import websockets

    rec = CsvRecorder(out_dir)
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        except NotImplementedError:      # pragma: no cover - platform dependent
            pass

    deadline = asyncio.get_event_loop().time() + hours * 3600
    sub = {"APIKey": api_key, "BoundingBoxes": bbox or _bbox(),
           "FilterMessageTypes": sorted(_POS_TYPES) + ["ShipStaticData"]}
    last_flush = 0.0

    while not stop.is_set() and asyncio.get_event_loop().time() < deadline:
        try:
            async with websockets.connect(_URL, ping_interval=20, max_size=2 ** 22) as ws:
                await ws.send(json.dumps(sub))
                print(f"connected; bbox={sub['BoundingBoxes']}", file=sys.stderr, flush=True)
                while not stop.is_set() and asyncio.get_event_loop().time() < deadline:
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=45)
                    except asyncio.TimeoutError:
                        continue
                    msg = json.loads(raw)
                    mt = msg.get("MessageType")
                    if mt == "SubscriptionConfirmation":
                        continue
                    if msg.get("error"):
                        raise RuntimeError(f"aisstream error: {msg['error']}")
                    if mt == "ShipStaticData":
                        rec.note_static(msg)
                    elif mt in _POS_TYPES:
                        rec.write_position(msg)
                    now = asyncio.get_event_loop().time()
                    if now - last_flush > 10:
                        last_flush = now
                        rec.flush()
                        print(f"rows={rec.rows} vessels={len(rec.mmsi)} "
                              f"static={rec.statics} -> {rec.current.name}",
                              file=sys.stderr, flush=True)
        except Exception as e:                       # reconnect on any drop
            if stop.is_set():
                break
            rec.reconnects += 1
            print(f"disconnected ({type(e).__name__}: {e}); retrying in 5s",
                  file=sys.stderr, flush=True)
            await asyncio.sleep(5)

    rec.close()
    print(f"DONE rows={rec.rows} vessels={len(rec.mmsi)} files in {out_dir}",
          file=sys.stderr, flush=True)
    return out_dir


# --- captured CSV -> replayable golden window ----------------------------
def slice_to_golden(csv_paths, bbox: tuple[float, float, float, float],
                    start: datetime, end: datetime, *, window_id: str) -> Path:
    """bbox = (min_lat, min_lon, max_lat, max_lon). Reuses the Marine Cadastre
    row->payload mapping, so the output loads through replay/golden.py."""
    from .marine_cadastre import _payload, golden_dir

    min_lat, min_lon, max_lat, max_lon = bbox
    out = golden_dir() / f"{window_id}.ndjson"
    out.parent.mkdir(parents=True, exist_ok=True)
    n, vessels = 0, set()
    with out.open("w") as fh:
        for p in ([csv_paths] if isinstance(csv_paths, (str, Path)) else csv_paths):
            with Path(p).open(newline="") as src:
                for row in csv.DictReader(src):
                    try:
                        dt = datetime.fromisoformat(row["BaseDateTime"])
                        dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
                        lat, lon = float(row["LAT"]), float(row["LON"])
                    except (ValueError, KeyError, TypeError):
                        continue
                    if not (start <= dt <= end):
                        continue
                    if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
                        continue
                    pl = _payload(row)
                    if pl is None:
                        continue
                    fh.write(json.dumps({"received_at": dt.isoformat(), "payload": pl}) + "\n")
                    n += 1
                    vessels.add(pl["MetaData"]["MMSI"])
    (out.with_suffix(".meta.json")).write_text(json.dumps(
        {"window_id": window_id, "source": "aisstream.io (live capture)",
         "provenance": "live", "bbox_latlon": list(bbox),
         "start": start.isoformat(), "end": end.isoformat(),
         "n_messages": n, "n_vessels": len(vessels)}, indent=2))
    print(f"{n} messages / {len(vessels)} vessels -> {out}", file=sys.stderr)
    return out


def _main() -> int:
    ap = argparse.ArgumentParser(description="Capture live AIS from aisstream.io to CSV")
    ap.add_argument("--hours", type=float, default=6.0)
    ap.add_argument("--out", default=str(repo_root() / "data" / "live"))
    ap.add_argument("--bbox", default=None, help="s_lat,w_lon,n_lat,e_lon")
    a = ap.parse_args()
    key = os.environ.get(_API_KEY_ENV)
    if not key:
        print(f"set {_API_KEY_ENV}", file=sys.stderr)
        return 2
    bbox = None
    if a.bbox:
        s, w, n, e = (float(x) for x in a.bbox.split(","))
        bbox = [[[s, w], [n, e]]]
    asyncio.run(record(key, Path(a.out), a.hours, bbox))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
