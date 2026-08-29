"""On-disk replay store for AIS: how archived windows actually get served.

There is no free public API that returns raw historical AIS positions for
the Black Sea. Commercial satellite-AIS history exists (Spire, Kpler,
Windward) and the build plan is explicit that we must not depend on it.
What a real deployment does instead -- and what the ingest workers in build
plan Section 5 are for -- is *record its own live feed* and replay it.

So the archive path here is honest about its shape: whatever the live
connectors heard gets appended to a day-partitioned NDJSON store, and an
archived :class:`~maritime_sa.sources.base.Window` reads back out of it.
That gives genuine "old data" for retro-validation and forensic replay over
any period the system has been running, and it degrades to "no coverage for
that window" -- never to silence pretending to be a clean sea -- for periods
it has not.

The format is deliberately dumb: one JSON object per line, partitioned by
UTC day, so a window read touches only the days it spans and an operator can
grep it.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..ais import AisFeed, AisPositionReport, AisStaticReport
from .base import SourceReport, SourceUnavailable, Window, cache_dir

SOURCE = "ais_store"


def store_dir() -> Path:
    """Where the day files live. Read-only is a supported state.

    The committed store is mounted ``:ro`` into the container, which replays
    it and never records into it, so this mirrors :func:`cache_dir` and does
    not insist on being able to create the directory it is about to read.
    """

    d = cache_dir() / "ais"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        if not d.is_dir():
            raise
    return d


def _day_key(t: float) -> str:
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d")


def _days_spanned(window: Window) -> list[str]:
    days: list[str] = []
    t = window.t0
    while t <= window.t1 + 86400:
        key = _day_key(t)
        if key not in days:
            days.append(key)
        if key == _day_key(window.t1):
            break
        t += 86400
    return days


def record(feed: AisFeed, *, source: str = "live") -> int:
    """Append a fetched feed to the store, partitioned by UTC day.

    Called after every successful live pull so today's stream becomes
    tomorrow's archive.

    Raises ``OSError`` if the store cannot be written -- the committed store
    is mounted read-only in the container, where recording is not the job.
    Callers report that as a failed *store* while leaving the AIS layer
    itself intact: the feed was heard, it just was not persisted.
    """

    buckets: dict[str, list[str]] = {}
    for p in feed.positions:
        row = p.to_dict()
        row["_k"] = "p"
        row["_src"] = source
        buckets.setdefault(_day_key(p.t), []).append(json.dumps(row))
    for s in feed.statics:
        row = {
            "_k": "s", "_src": source, "mmsi": s.mmsi, "t": s.t, "imo": s.imo,
            "name": s.name, "callsign": s.callsign, "ship_type": s.ship_type,
            "to_bow_m": s.to_bow_m, "to_stern_m": s.to_stern_m,
            "to_port_m": s.to_port_m, "to_starboard_m": s.to_starboard_m,
            "destination": s.destination, "draught_m": s.draught_m,
        }
        buckets.setdefault(_day_key(s.t), []).append(json.dumps(row))

    n = 0
    for day, rows in buckets.items():
        with (store_dir() / f"{day}.ndjson").open("a") as fh:
            for row in rows:
                fh.write(row + "\n")
                n += 1
    return n


def _position_from_row(row: dict) -> AisPositionReport:
    return AisPositionReport(
        mmsi=row["mmsi"], t=row["t"], lat=row["lat"], lon=row["lon"],
        sog_kn=row.get("sog_kn"), cog_deg=row.get("cog_deg"),
        heading_deg=row.get("heading_deg"), rot_deg_min=row.get("rot_deg_min"),
        nav_status=row.get("nav_status"), utc_second=row.get("utc_second"),
        position_accuracy=row.get("position_accuracy"), raim=row.get("raim"),
        receiver_id=row.get("receiver_id"), raw_ref=row.get("raw_ref"),
    )


def _static_from_row(row: dict) -> AisStaticReport:
    return AisStaticReport(
        mmsi=row["mmsi"], t=row["t"], imo=row.get("imo"), name=row.get("name"),
        callsign=row.get("callsign"), ship_type=row.get("ship_type"),
        to_bow_m=row.get("to_bow_m"), to_stern_m=row.get("to_stern_m"),
        to_port_m=row.get("to_port_m"), to_starboard_m=row.get("to_starboard_m"),
        destination=row.get("destination"), draught_m=row.get("draught_m"),
    )


def fetch(window: Window) -> tuple[AisFeed, SourceReport]:
    """Read back every record the store holds inside ``window``.

    Statics are taken from the whole day rather than strictly inside the
    window: identity is slowly varying, and a message-5 broadcast an hour
    before the window still describes the same hull.
    """

    positions: list[AisPositionReport] = []
    statics: list[AisStaticReport] = []
    days = _days_spanned(window)
    present = 0

    for day in days:
        path = store_dir() / f"{day}.ndjson"
        if not path.exists():
            continue
        present += 1
        with path.open() as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("_k") == "s":
                    statics.append(_static_from_row(row))
                    continue
                t = row.get("t")
                if t is None or not window.contains(t):
                    continue
                if not window.clip(row.get("lat", 999), row.get("lon", 999)):
                    continue
                positions.append(_position_from_row(row))

    if present == 0:
        raise SourceUnavailable(
            SOURCE,
            f"no recorded coverage for {days[0]}..{days[-1]} "
            f"(the store only holds days this system was running)",
        )

    positions.sort(key=lambda r: r.t)
    feed = AisFeed(positions=positions, statics=statics)
    return feed, SourceReport(
        source=SOURCE,
        layer="ais",
        mode="archive",
        ok=bool(positions),
        detail=(
            f"{len(positions)} positions / {len({p.mmsi for p in positions})} MMSIs "
            f"replayed from {present} recorded day(s)"
            if positions
            else f"{present} day file(s) present but nothing inside the window"
        ),
        records=len(positions) + len(statics),
        endpoint=str(store_dir()),
    )


def coverage() -> list[tuple[str, int]]:
    """(day, record count) for everything the store holds -- what can be replayed."""

    out = []
    for path in sorted(store_dir().glob("*.ndjson")):
        with path.open() as fh:
            out.append((path.stem, sum(1 for _ in fh)))
    return out


def spans() -> list[dict[str, Any]]:
    """Per-day extent of the store: what a time scrubber may actually scrub.

    :func:`coverage` counts rows, which is enough for an operator but not for
    a timeline: a day file holding four minutes of traffic and one holding
    six hours both read as "a day". So this reports the real first and last
    position timestamp in each file.

    The distinction matters beyond cosmetics. The store is whatever this
    system happened to hear, so it is sparse and unevenly spaced, and a
    scrubber drawn as one smooth bar would imply continuous observation the
    receivers never had -- the "absence of evidence" failure the ledger is
    built to avoid, reintroduced in the UI. The client is expected to draw
    these spans as islands, not to interpolate between them.
    """

    out: list[dict[str, Any]] = []
    for path in sorted(store_dir().glob("*.ndjson")):
        t_min: float | None = None
        t_max: float | None = None
        positions = 0
        statics = 0
        mmsis: set[int] = set()
        with path.open() as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("_k") == "s":
                    statics += 1
                    continue
                t = row.get("t")
                if t is None:
                    continue
                positions += 1
                if row.get("mmsi") is not None:
                    mmsis.add(row["mmsi"])
                t_min = t if t_min is None else min(t_min, t)
                t_max = t if t_max is None else max(t_max, t)
        if t_min is None:
            continue
        out.append(
            {
                "day": path.stem,
                "t0": t_min,
                "t1": t_max,
                "positions": positions,
                "statics": statics,
                "mmsis": len(mmsis),
            }
        )
    return out
