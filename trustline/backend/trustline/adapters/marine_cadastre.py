"""Historical AIS from NOAA Marine Cadastre (§2.5.1).

Free, no account. US coastal waters — wrong sea, right format, real vessel
dynamics. Algorithm dev + calibration only; never in a validation claim
(labelled 'CALIBRATION' on /about/provenance, kept out of §11).

    # one command: download the day, slice the window, register the golden file
    python -m trustline.adapters.marine_cadastre --date 2023-12-15 \
        --bbox 40.30,-74.30,40.80,-73.65 --start 2023-12-15T14:00:00 \
        --hours 3 --window-id noaa-ny-harbor

Writes data/golden/<window-id>.ndjson in the aisstream recorder shape, so
replay/golden.py loads it unchanged.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .base import network_mode

_BASE = "https://coast.noaa.gov/htdata/CMSP/AISDataHandler"


def golden_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "data" / "golden"


def cache_dir() -> Path:
    d = Path(__file__).resolve().parents[3] / "data" / "fixtures" / "marine_cadastre"
    d.mkdir(parents=True, exist_ok=True)
    return d


def download_day(date: str) -> Path:
    """date = YYYY-MM-DD. Returns the local zip path (cached)."""
    y, m, d = date.split("-")
    dst = cache_dir() / f"AIS_{y}_{m}_{d}.zip"
    if dst.exists():
        return dst
    if network_mode() == "offline":
        raise FileNotFoundError(f"{dst} not cached and NETWORK_MODE=offline")
    url = f"{_BASE}/{y}/AIS_{y}_{m}_{d}.zip"
    print(f"downloading {url} …", file=sys.stderr)
    with urllib.request.urlopen(url, timeout=1200) as r, dst.open("wb") as fh:  # noqa: S310
        while chunk := r.read(1 << 20):
            fh.write(chunk)
    return dst


def _f(v):
    try:
        return float(v)
    except (ValueError, TypeError):
        return None


def _i(v):
    try:
        return int(float(v))
    except (ValueError, TypeError):
        return None


def _dt(s):
    try:
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def _payload(row: dict) -> dict | None:
    mmsi = _i(row.get("MMSI"))
    if mmsi is None or _f(row.get("LAT")) is None:
        return None
    return {
        "MessageType": "PositionReport",
        "MetaData": {"MMSI": mmsi, "ShipName": (row.get("VesselName") or "").strip(),
                     "time_utc": row.get("BaseDateTime")},
        "Message": {"PositionReport": {
            "MessageID": 1, "UserID": mmsi,
            "Latitude": _f(row["LAT"]), "Longitude": _f(row["LON"]),
            "Sog": _f(row.get("SOG")), "Cog": _f(row.get("COG")),
            "TrueHeading": _i(row.get("Heading")), "NavigationalStatus": _i(row.get("Status")),
        }},
        "_static": {
            "imo": _i(row.get("IMO")) if (row.get("IMO") or "").isdigit() else None,
            "name": (row.get("VesselName") or "").strip() or None,
            "call_sign": (row.get("CallSign") or "").strip() or None,
            "ship_type": _i(row.get("VesselType")),
            "length": _f(row.get("Length")), "width": _f(row.get("Width")),
        },
    }


def extract_window(zip_path, bbox: tuple[float, float, float, float],
                   start: datetime, end: datetime, *, window_id: str) -> Path:
    min_lat, min_lon, max_lat, max_lon = bbox
    out = golden_dir() / f"{window_id}.ndjson"
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    vessels: set[int] = set()
    with zipfile.ZipFile(zip_path) as zf:
        name = next(x for x in zf.namelist() if x.lower().endswith(".csv"))
        with zf.open(name) as raw, out.open("w") as fh:
            for row in csv.DictReader(io.TextIOWrapper(raw, "utf-8", newline="")):
                dt = _dt(row.get("BaseDateTime", ""))
                if dt is None or not (start <= dt <= end):
                    continue
                try:
                    lat, lon = float(row["LAT"]), float(row["LON"])
                except (ValueError, KeyError):
                    continue
                if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
                    continue
                p = _payload(row)
                if p is None:
                    continue
                fh.write(json.dumps({"received_at": dt.isoformat(), "payload": p}) + "\n")
                n += 1
                vessels.add(p["MetaData"]["MMSI"])
    (out.with_suffix(".meta.json")).write_text(json.dumps(
        {"window_id": window_id, "source": "NOAA Marine Cadastre", "provenance": "calibration",
         "bbox_latlon": list(bbox), "start": start.isoformat(), "end": end.isoformat(),
         "n_messages": n, "n_vessels": len(vessels)}, indent=2))
    print(f"{n} messages / {len(vessels)} vessels -> {out}", file=sys.stderr)
    return out


def _main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--zip", help="local AIS_YYYY_MM_DD.zip")
    g.add_argument("--date", help="YYYY-MM-DD — download (and cache) that day")
    ap.add_argument("--bbox", required=True, help="min_lat,min_lon,max_lat,max_lon")
    ap.add_argument("--start", required=True)
    ap.add_argument("--hours", type=float, default=3.0)
    ap.add_argument("--window-id", required=True)
    a = ap.parse_args()
    zip_path = a.zip or download_day(a.date)
    bbox = tuple(float(x) for x in a.bbox.split(","))
    start = _dt(a.start)
    extract_window(zip_path, bbox, start, start + timedelta(hours=a.hours), window_id=a.window_id)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
