"""Live ADS-B -> the ADS-B contribution to the ambient interference field.

Tech doc, "The ambient field": the fraction of aircraft in a cell reporting
NIC/NACp below threshold is *the strong contribution*, because "an adversary
spoofing one hull's AIS cannot make overflying aircraft degrade. It is
evidence they can't forge." This is the live half of that layer; the daily
archive is :mod:`maritime_sa.sources.gpsjam`.

Source is ``adsb.lol``, a community ADS-B aggregator with no key required,
which exposes per-aircraft ``nic`` (navigation integrity category) and
``nac_p`` (position accuracy category) -- the two fields the whole method
depends on. Its query surface is radial, so the basin is covered by tiling
overlapping 250 nm discs.

Threshold choice, stated because it is load-bearing: an aircraft counts as
degraded at ``NIC < 7`` (containment radius worse than 0.2 nm) or
``NACp < 8`` (95% position error worse than 0.05 nm). These are the
gpsjam-style cutoffs, so the live and archived halves of this layer mean the
same thing and can be compared across a window that spans both.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict
from typing import Any

from ..interference import CELL_DEG, InterferenceField
from .base import SourceReport, SourceUnavailable, Window, http_get

SOURCE = "adsb.lol"
ENDPOINT = "https://api.adsb.lol/v2/lat/{lat}/lon/{lon}/dist/{dist}"

NIC_DEGRADED_BELOW = 7
NACP_DEGRADED_BELOW = 8
_DISC_RADIUS_NM = 250

# Overlapping discs covering the basin: NW shelf, centre, and the Caucasus
# end. Radial queries, so three is enough for 27E..42E / 41N..47N.
_DISCS = ((45.6, 30.6), (43.2, 34.0), (42.3, 39.0))


def _is_degraded(ac: dict[str, Any]) -> bool | None:
    """Degraded / clean / unknown for one aircraft.

    ``None`` means the aircraft did not report the integrity fields at all,
    which is not the same as reporting them as good -- it must not be
    counted either way, or a fleet of old transponders reads as a jammer.
    """

    nic = ac.get("nic")
    nacp = ac.get("nac_p")
    if nic is None and nacp is None:
        return None
    if nic is not None and int(nic) < NIC_DEGRADED_BELOW:
        return True
    if nacp is not None and int(nacp) < NACP_DEGRADED_BELOW:
        return True
    return False


def _cell(lat: float, lon: float) -> tuple[int, int]:
    return int(math.floor(lat / CELL_DEG)), int(math.floor(lon / CELL_DEG))


def fetch(window: Window, field: InterferenceField | None = None) -> tuple[InterferenceField, SourceReport]:
    """Sample every aircraft over the basin and bin NIC/NACp into 0.25 deg cells."""

    if not window.is_live:
        raise SourceUnavailable(SOURCE, "live snapshot only; use gpsjam for archived days")

    field = field if field is not None else InterferenceField()
    seen: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    for lat, lon in _DISCS:
        url = ENDPOINT.format(lat=lat, lon=lon, dist=_DISC_RADIUS_NM)
        try:
            payload = http_get(SOURCE, url, timeout=25.0)
        except SourceUnavailable as exc:
            errors.append(exc.reason)
            continue
        for ac in payload.get("ac") or []:
            hex_id = ac.get("hex")
            if hex_id and ac.get("lat") is not None and ac.get("lon") is not None:
                seen[hex_id] = ac        # discs overlap; dedupe by ICAO hex

    if not seen:
        raise SourceUnavailable(SOURCE, "; ".join(errors) or "no aircraft returned over the basin")

    # bin into the field's own 0.25 deg cells
    buckets: dict[tuple[int, int], list[bool]] = defaultdict(list)
    for ac in seen.values():
        lat, lon = float(ac["lat"]), float(ac["lon"])
        if not window.clip(lat, lon):
            continue
        state = _is_degraded(ac)
        if state is None:
            continue
        buckets[_cell(lat, lon)].append(state)

    t = min(window.t1, time.time())
    cells = 0
    degraded_total = 0
    for (ci, cj), states in buckets.items():
        lat = (ci + 0.5) * CELL_DEG
        lon = (cj + 0.5) * CELL_DEG
        frac = sum(states) / len(states)
        field.add_adsb(lat, lon, t, frac_low_nic=frac, aircraft=len(states))
        cells += 1
        degraded_total += sum(states)

    usable = sum(len(v) for v in buckets.values())
    return field, SourceReport(
        source=SOURCE,
        layer="interference",
        mode="live",
        ok=cells > 0,
        detail=(
            f"{len(seen)} aircraft over the basin, {usable} reporting NIC/NACp, "
            f"{degraded_total} degraded, binned into {cells} cells"
        ),
        records=cells,
        endpoint=ENDPOINT.format(lat="*", lon="*", dist=_DISC_RADIUS_NM),
    )
