"""Load a recorded AIS window (aisstream / Marine Cadastre NDJSON) into pipeline
inputs. Real capture -> deterministic replay; no network (P6)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from ..ingest.normalize import normalize, static_from
from ..models import AisMessage, VesselStatic
from ..pipeline import VesselInput


def golden_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "data" / "golden"


def list_windows() -> list[str]:
    return sorted(p.stem for p in golden_dir().glob("*.ndjson"))


def window_meta(window: str) -> dict:
    p = golden_dir() / f"{window}.meta.json"
    return json.loads(p.read_text()) if p.exists() else {}


def _mid_flag(mmsi: int) -> int:
    return int(str(mmsi)[:3]) if len(str(mmsi)) == 9 else 0


def load_vessel_inputs(window: str | Path) -> tuple[list[VesselInput], datetime, datetime]:
    path = Path(window)
    if not path.is_absolute():
        path = golden_dir() / path
    if path.suffix != ".ndjson":
        path = path.with_suffix(".ndjson")

    by_mmsi: dict[int, list[AisMessage]] = {}
    statics: dict[int, VesselStatic] = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        payload = rec.get("payload", rec)
        rx = rec.get("received_at")
        rx_dt = datetime.fromisoformat(rx) if rx else None
        mmsi_hint = (payload.get("MetaData") or {}).get("MMSI")
        mid = f"{path.stem}:{mmsi_hint}:{rx}"
        m = normalize(payload, received_at=rx_dt, source=f"replay:{path.stem}", msg_id=mid)
        st = static_from(payload)
        if st is not None:
            statics[st.mmsi] = st
        if m is not None and m.has_position:
            by_mmsi.setdefault(m.mmsi, []).append(m)

    vessels: list[VesselInput] = []
    for mmsi, msgs in by_mmsi.items():
        msgs.sort(key=lambda x: x.received_at)
        vessels.append(VesselInput(mmsi=mmsi, messages=msgs, static=statics.get(mmsi),
                                   operator_key=None, flag=_mid_flag(mmsi)))
    all_t = [m.received_at for v in vessels for m in v.messages]
    if not all_t:
        raise ValueError(f"no positional AIS messages in {path}")
    return vessels, min(all_t), max(all_t)
