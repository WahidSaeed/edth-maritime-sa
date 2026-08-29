"""Bounded LLM usage (§10). Three uses, no others:
  L1 NAVTEX parsing        — warning text -> validated geofence JSON
  L2 explanation rendering — EvidenceCard -> plain-language paragraph (no new facts)
  L3 NL query -> filter    — validated parameterized query object, never raw SQL

Forbidden anywhere: gap classification, PIS, character, neighborhood, identity,
association, verdict assignment. integrity/ and tracks/ must not import this
module (enforced by tests/test_boundaries.py).

Every path has a deterministic offline fallback — the system is fully functional
with the LLM disabled.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime

from .base import Adapter, network_mode

_API_KEY_ENV = "FEATHERLESS_API_KEY"
_BASE_URL = "https://api.featherless.ai/v1/chat/completions"
_MODEL = "meta-llama/Meta-Llama-3.1-8B-Instruct"


@dataclass(frozen=True)
class NavtexGeofence:
    kind: str
    polygon: list[tuple[float, float]]
    valid_from: datetime | None
    valid_to: datetime | None
    source_text: str
    parsed_by: str


class FeatherlessAdapter(Adapter):
    name = "featherless"

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or os.environ.get(_API_KEY_ENV)

    def available(self) -> bool:
        return bool(self.api_key) and network_mode() != "offline"

    # L1
    def parse_navtex(self, text: str) -> NavtexGeofence | None:
        gf = None
        if self.available():
            try:
                raw = self._chat(
                    system=('Extract the navigational-warning area as strict JSON: '
                            '{"kind": str, "polygon": [[lon,lat],...], "valid_from": iso8601|null, '
                            '"valid_to": iso8601|null}. Decimal degrees. No prose.'),
                    user=text)
                gf = _to_geofence(json.loads(_first_json(raw)), text, "llm")
            except Exception:
                gf = None
        if gf is None:
            gf = _regex_navtex(text)
        if gf is None:
            return None
        return gf if validate_geofence(gf) else None

    # L2
    def render_explanation(self, card: dict) -> str:
        if self.available():
            try:
                return self._chat(
                    system=("You are a watch-officer assistant. Rewrite the given verdict record as one "
                            "plain-language paragraph. Do not add facts. Do not change the verdict. Do "
                            "not speculate about intent."),
                    user=json.dumps(_card_digest(card))).strip()
            except Exception:
                pass
        return template_explanation(card)

    # L3
    def query_to_filter(self, nl: str) -> dict:
        return nl_query_fallback(nl)

    def _chat(self, system: str, user: str) -> str:
        import urllib.request

        body = json.dumps({"model": _MODEL, "temperature": 0,
                           "messages": [{"role": "system", "content": system},
                                        {"role": "user", "content": user}]}).encode()
        req = urllib.request.Request(_BASE_URL, data=body,
                                    headers={"Authorization": f"Bearer {self.api_key}",
                                             "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
            return json.loads(resp.read())["choices"][0]["message"]["content"]


_COORD_RE = re.compile(
    r"(\d{1,3})[-\s](\d{1,2}(?:\.\d+)?)\s*([NS])\s+(\d{1,3})[-\s](\d{1,2}(?:\.\d+)?)\s*([EW])", re.I)


def _first_json(s: str) -> str:
    i, j = s.find("{"), s.rfind("}")
    return s[i:j + 1] if i >= 0 and j > i else s


def _dm_to_deg(d, m, hemi) -> float:
    val = int(d) + float(m) / 60.0
    return -val if hemi.upper() in ("S", "W") else val


def _regex_navtex(text: str) -> NavtexGeofence | None:
    pts = [(_dm_to_deg(m[3], m[4], m[5]), _dm_to_deg(m[0], m[1], m[2])) for m in _COORD_RE.findall(text)]
    if len(pts) < 3:
        return None
    kind = "firing" if re.search(r"firing|gunnery|live fire", text, re.I) else "warning"
    return NavtexGeofence(kind, pts, None, None, text, "regex-fallback")


def _to_geofence(data: dict, text: str, by: str) -> NavtexGeofence:
    poly = [(float(x), float(y)) for x, y in data["polygon"]]
    return NavtexGeofence(str(data.get("kind", "warning")), poly, _iso(data.get("valid_from")),
                          _iso(data.get("valid_to")), text, by)


def _iso(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


def validate_geofence(gf: NavtexGeofence, aoi_bbox=(30.0, 45.0, 33.0, 47.5)) -> bool:
    lo_lon, lo_lat, hi_lon, hi_lat = aoi_bbox
    if len(gf.polygon) < 3:
        return False
    for lon, lat in gf.polygon:
        if not (lo_lon - 1 <= lon <= hi_lon + 1 and lo_lat - 1 <= lat <= hi_lat + 1):
            return False
    area = _shoelace(gf.polygon)
    return 1e-4 < area < 5.0


def _shoelace(poly) -> float:
    s = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]))
    return abs(s) / 2.0


def _card_digest(card: dict) -> dict:
    return {"verdict": card["verdict"], "headline": card["headline"],
            "observability": card["observability"], "posterior_p": card["posterior_p"],
            "evidence": [t["summary"] for t in card.get("observations", []) + card.get("inferences", [])],
            "considered_and_rejected": [h["why"] for h in card["considered_and_rejected"]],
            "limits": card["limits"]}


def template_explanation(card: dict) -> str:
    terms = card.get("observations", []) + card.get("inferences", [])
    pos = "; ".join(t["summary"] for t in terms if t["db"] > 0) or "no positive indicators"
    neg = "; ".join(t["summary"] for t in terms if t["db"] < 0) or "no exculpatory findings"
    rej = "; ".join(h["why"] for h in card["considered_and_rejected"])
    return (f"{card['headline']} Observability is {card['observability']}. Supporting: {pos}. "
            f"Against: {neg}. Rejected hypotheses: {rej}. Limits: {' '.join(card['limits'])}")


_FIELD_WHITELIST = {"mmsi", "ship_type", "verdict", "observability", "gap_class",
                    "within_nm_of_corridor", "window"}


def nl_query_fallback(nl: str) -> dict:
    q = nl.lower()
    filt: dict = {"fields": {}, "raw": nl}
    if m := re.search(r"within (\d+(?:\.\d+)?)\s*nm", q):
        filt["fields"]["within_nm_of_corridor"] = {"op": "lt", "value": float(m.group(1))}
    if m := re.search(r"last (\d+)\s*hour", q):
        filt["fields"]["window"] = {"op": "within_hours", "value": int(m.group(1))}
    if any(k in q for k in ("went dark", "silent", "gap", "dark")):
        filt["fields"]["gap_class"] = {"op": "in", "value": ["UNEXPLAINED", "DEFENSIVE_SILENCE"]}
    if any(k in q for k in ("fabricat", "spoof")):
        filt["fields"]["verdict"] = {"op": "eq", "value": "POSITION_FABRICATED"}
    for f in filt["fields"]:
        if f not in _FIELD_WHITELIST:
            raise ValueError(f"field {f} not in whitelist")
    return filt
