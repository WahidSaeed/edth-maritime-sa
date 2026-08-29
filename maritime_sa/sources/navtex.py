"""Navigational warnings from the NGA Maritime Safety Information broadcast.

Build plan Section 3: mine danger areas, restricted zones and corridor changes
are a *free, unstructured, underused* layer. This connector turns the NGA
broadcast-warning feed into :class:`~maritime_sa.geofence.Zone` geometry, which
replaces the hand-placed mine box the seeded scenario carries.

Why this feed: it needs no key, it is the authoritative relay for Ukrainian
coastal warnings, and it is currently carrying both the mining areas off Odesa
and the Ukrainian coastal-approach instructions that define the corridor.

Two things about it are easy to get wrong:

* **Black Sea warnings do not come back under NAVAREA III.** They are relayed
  as HYDROLANT (``navArea`` "A", subregion 55). Filtering on ``navArea=III``
  returns an empty list, which would look like "no warnings in force" rather
  than "wrong query" -- the absence-of-evidence trap (build plan Section 10).
  We therefore pull everything active and filter on geography.
* A single warning routinely carries **several lettered sub-areas** ("AREAS
  BOUND BY: A. ... B. ..."). Parsing all its coordinates into one polygon
  would draw a meaningless hull spanning the gaps between them, so each
  lettered block becomes its own zone.

Anything we cannot geo-reference is still returned as text for the forensic
package's ``navtex_in_force`` -- a warning we could not parse is not a warning
that stopped applying.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..geodesy import LatLon
from ..geofence import Zone, ZoneKind, circle_polygon
from .base import SourceReport, SourceUnavailable, Window, http_get

SOURCE = "nga_msi"
URL = "https://msi.nga.mil/api/publications/broadcast-warn"

# "46-22.50N 030-45.10E" -- degrees-decimal minutes, the broadcast convention.
_COORD = re.compile(
    r"(\d{1,3})-(\d{1,2}(?:\.\d+)?)\s*([NS])\s+(\d{1,3})-(\d{1,2}(?:\.\d+)?)\s*([EW])",
    re.I,
)
# A lettered sub-area marker at the start of a clause: " A. ", "\nB. ".
_SUBAREA = re.compile(r"(?:^|[\s.])([A-Z])\.\s")
# "WITHIN FIVE MILES OF", "WITHIN 5 MILES OF"
_RADIUS = re.compile(r"WITHIN\s+([A-Z0-9.]+)\s+(?:NAUTICAL\s+)?MILES?\s+OF", re.I)

_WORD_NUM = {
    "ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5, "SIX": 6, "SEVEN": 7,
    "EIGHT": 8, "NINE": 9, "TEN": 10, "TWELVE": 12, "FIFTEEN": 15, "TWENTY": 20,
}

# Words that mark a warning as a mine hazard rather than generic caution.
_MINE_WORDS = ("MINE", "MINING", "MINES", "UNEXPLODED", "ORDNANCE")


def _dm_to_deg(deg: str, minutes: str, hemi: str) -> float:
    val = int(deg) + float(minutes) / 60.0
    return -val if hemi.upper() in ("S", "W") else val


def _coords(text: str) -> list[LatLon]:
    out: list[LatLon] = []
    for d1, m1, h1, d2, m2, h2 in _COORD.findall(text):
        lat = _dm_to_deg(d1, m1, h1)
        lon = _dm_to_deg(d2, m2, h2)
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            out.append(LatLon(lat, lon))
    return out


def _radius_nm(text: str) -> float | None:
    m = _RADIUS.search(text)
    if not m:
        return None
    tok = m.group(1).upper()
    if tok in _WORD_NUM:
        return float(_WORD_NUM[tok])
    try:
        return float(tok)
    except ValueError:
        return None


def _blocks(text: str) -> list[str]:
    """Split a warning into its lettered sub-areas, or return it whole.

    Only splits when at least two lettered markers each carry coordinates --
    otherwise "DNC 10. A. ..." style prose would be shredded into fragments
    that each lose their geometry.
    """

    marks = [(m.start(1), m.group(1)) for m in _SUBAREA.finditer(text)]
    if len(marks) < 2:
        return [text]
    chunks: list[str] = []
    for i, (pos, _letter) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        chunks.append(text[pos:end])
    if sum(1 for c in chunks if len(_coords(c)) >= 3) >= 2:
        return chunks
    return [text]


def _kind(text: str) -> ZoneKind:
    upper = text.upper()
    if any(w in upper for w in _MINE_WORDS):
        return ZoneKind.MINE_DANGER
    return ZoneKind.NAVTEX_WARNING


@dataclass(slots=True)
class NavtexResult:
    zones: list[Zone]
    warnings: list[dict[str, Any]]      # verbatim, for forensic navtex_in_force
    considered: int                     # active warnings pulled
    in_aoi: int                         # of those, relevant to the AOI


def _relevant(w: dict[str, Any], window: Window) -> bool:
    """Keep a warning if it geo-references into the AOI, or names the basin.

    Text matching alone would drag in Baltic mine warnings; coordinates alone
    would drop the Ukrainian corridor instructions, whose route description is
    prose. Either test passing is enough, and the geographic one wins when both
    apply.
    """

    text = w.get("text") or ""
    for p in _coords(text):
        if window.clip(p.lat, p.lon):
            return True
    upper = text.upper()
    return any(k in upper for k in ("BLACK SEA", "ODESA", "ODESSA", "UKRAINE"))


def fetch(window: Window) -> tuple[NavtexResult, SourceReport]:
    """Active navigational warnings intersecting the AOI, as zones."""

    payload = http_get(SOURCE, URL,
                       params={"output": "json", "status": "active"},
                       cache=not window.is_live)
    active = payload.get("broadcast-warn") or []
    if not active:
        raise SourceUnavailable(SOURCE, "broadcast feed returned no active warnings")

    relevant = [w for w in active if _relevant(w, window)]

    zones: list[Zone] = []
    for w in relevant:
        text = (w.get("text") or "").strip()
        area, num, year = w.get("navArea"), w.get("msgNumber"), w.get("msgYear")
        ident = f"{area}-{num}/{year}"
        for i, block in enumerate(_blocks(text)):
            pts = [p for p in _coords(block)]
            poly: tuple[LatLon, ...] | None = None
            if len(pts) >= 3:
                poly = tuple(pts)
            elif len(pts) == 1:
                r = _radius_nm(block)
                if r:
                    poly = tuple(circle_polygon(pts[0], r))
            if poly is None:
                continue
            if not any(window.clip(p.lat, p.lon) for p in poly):
                continue        # a sub-area of a Black Sea warning that sits elsewhere
            suffix = f"-{chr(ord('A') + i)}" if i or len(_blocks(text)) > 1 else ""
            zones.append(Zone(
                zone_id=f"NGA-{num}-{year}{suffix}",
                # classify on the WHOLE warning: "MINING OPERATIONS IN PROGRESS
                # ... AREAS BOUND BY: A. ..." keeps the hazard word in the
                # preamble, so classifying per sub-area would call every one of
                # them a generic caution.
                kind=_kind(text),
                polygon=poly,
                name=f"NGA broadcast warning {ident}",
                text=text[:2000],
                source="NGA Maritime Safety Information (msi.nga.mil)",
            ))

    result = NavtexResult(
        zones=zones,
        warnings=[{"id": f"{w.get('navArea')}-{w.get('msgNumber')}/{w.get('msgYear')}",
                   "nav_area": w.get("navArea"), "subregion": w.get("subregion"),
                   "issued": w.get("issueDate"), "text": (w.get("text") or "").strip()}
                  for w in relevant],
        considered=len(active),
        in_aoi=len(relevant),
    )
    n_mine = sum(1 for z in zones if z.kind is ZoneKind.MINE_DANGER)
    report = SourceReport(
        SOURCE, "navtex", window.mode, True,
        f"{len(active)} active broadcast warnings, {len(relevant)} for this basin, "
        f"{len(zones)} geo-referenced ({n_mine} mine danger)",
        len(zones), URL,
    )
    return result, report
