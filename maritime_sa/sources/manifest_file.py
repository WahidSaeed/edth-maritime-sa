"""The declared transit manifest, loaded from an operator-supplied file.

This connector deliberately has no upstream API, and that is a design
constraint rather than a gap. Build plan Section 0, inversion 1: "A
Baltic-style detector that scores 'dark = suspicious' would flag every
friendly ship in the corridor and miss the actual threat. The cooperative-
track source cannot be AIS. It has to be the declared transit manifest ...
That manifest is your ground truth; AIS is a noisy, partially-adversarial
secondary."

So reconstructing a manifest from AIS static messages -- which is the
tempting thing to do when a live feed is running and no manifest is at hand
-- would invert the one inversion the whole system is built on. It is not
done here. In live mode, with no file supplied, the manifest layer reports
itself unavailable and every contact is simply unmanifested; the pipeline
already treats "unmanifested" as *uncorroborated*, not as *hostile*.

The real article comes from USPA corridor reporting plus published
arrival/departure notices. Point ``MARITIME_MANIFEST`` at a JSON file whose
records match :class:`~maritime_sa.manifest.DeclaredTransit`, with ``etd`` /
``eta`` as either epoch seconds or ISO-8601.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..manifest import DeclaredTransit, Manifest
from .base import SourceReport, SourceUnavailable, Window

SOURCE = "manifest_file"
ENV_VAR = "MARITIME_MANIFEST"


def _time(value: Any, field: str) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise SourceUnavailable(SOURCE, f"bad {field}: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _transit(row: dict[str, Any], i: int) -> DeclaredTransit:
    missing = [k for k in ("vessel_name", "origin_port", "dest_port", "etd", "eta") if k not in row]
    if missing:
        raise SourceUnavailable(SOURCE, f"record {i}: missing {', '.join(missing)}")
    return DeclaredTransit(
        transit_id=str(row.get("transit_id") or f"TR-{i:04d}"),
        mmsi=int(row["mmsi"]) if row.get("mmsi") else None,
        imo=int(row["imo"]) if row.get("imo") else None,
        vessel_name=str(row["vessel_name"]),
        flag=row.get("flag"),
        declared_loa_m=row.get("declared_loa_m"),
        declared_beam_m=row.get("declared_beam_m"),
        origin_port=str(row["origin_port"]),
        dest_port=str(row["dest_port"]),
        etd=_time(row["etd"], "etd"),
        eta=_time(row["eta"], "eta"),
        corridor_id=str(row.get("corridor_id") or "ODESA-SW-01"),
        cargo=row.get("cargo"),
        crew=row.get("crew"),
        master_contactable=bool(row.get("master_contactable", True)),
        laden=row.get("laden"),
    )


def fetch(window: Window, path: str | os.PathLike[str] | None = None) -> tuple[Manifest, SourceReport]:
    """Load declared transits, keeping those active anywhere in the window."""

    raw_path = str(path or os.environ.get(ENV_VAR, "")).strip()
    if not raw_path:
        raise SourceUnavailable(
            SOURCE,
            f"no manifest supplied -- set {ENV_VAR} to a declared-transit JSON file; "
            "it is never reconstructed from AIS (build plan Section 0)",
        )
    file = Path(raw_path)
    if not file.exists():
        raise SourceUnavailable(SOURCE, f"{file} does not exist")

    try:
        payload = json.loads(file.read_text())
    except json.JSONDecodeError as exc:
        raise SourceUnavailable(SOURCE, f"{file}: malformed JSON: {exc}") from exc

    rows = payload.get("transits") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise SourceUnavailable(SOURCE, f"{file}: expected a list of transits or {{'transits': [...]}}")

    all_transits = [_transit(r, i) for i, r in enumerate(rows)]
    active = [t for t in all_transits if t.eta >= window.t0 and t.etd <= window.t1 + 6 * 3600]

    return Manifest(active), SourceReport(
        source=SOURCE,
        layer="manifest",
        mode=window.mode,
        ok=bool(active),
        detail=(f"{len(active)} of {len(all_transits)} declared transits active in the window"
                if active else f"{len(all_transits)} transits loaded, none active in the window"),
        records=len(active),
        endpoint=str(file),
    )
