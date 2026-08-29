"""Shared plumbing for the real data connectors.

Every connector in this package answers the same question for one layer of
the scene -- AIS, ambient GNSS interference, environment -- over an area of
interest and a time window, and does not care whether that window is *now*
or three months ago. :class:`Window` carries that distinction explicitly so
each connector can pick its live or its archive endpoint, and so the scene
can say which one it used.

Design rules carried from the build plan:

* Nothing here is imported at package import time by the offline path. The
  seeded scenario in :mod:`maritime_sa.scenario` must keep running with no
  network and no keys (build plan Section 9), so ``httpx`` and
  ``websockets`` are imported lazily inside the fetch calls.
* A missing key or an unreachable host is not an error, it is a *degraded
  layer*. Connectors raise :class:`SourceUnavailable`, the scene builder
  records it in :class:`Provenance`, and the pipeline reports the layer as
  unavailable rather than silently pretending it was clean. "Absence of
  evidence" is the dangerous failure mode (build plan Section 10).
* Archived responses are cached on disk. Retro-validation replays the same
  historical window many times and should not re-hit a public API for it.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# The Black Sea AOI, as a bounding box. Matches the basin the seeded
# scenario covers (Izmail to Batumi, Bosphorus to Mariupol).
BLACK_SEA_BBOX = (40.85, 27.35, 47.45, 41.95)   # (lat_min, lon_min, lat_max, lon_max)

# A window whose end is within this of wall-clock now counts as "live".
LIVE_HORIZON_S = 6 * 3600

_CACHE_ENV = "MARITIME_CACHE_DIR"
_DEFAULT_CACHE = Path.home() / ".cache" / "maritime-sa"

# Several of the community endpoints we depend on (adsb.lol in particular)
# reject requests carrying a bare library User-Agent. Identify the tool.
USER_AGENT = "maritime-sa/0.1 (+https://github.com/edth-maritime-sa)"


class SourceUnavailable(RuntimeError):
    """A layer could not be fetched: no key, no network, or no coverage.

    Carries the layer name so the scene builder can degrade that one layer
    and record why, instead of failing the whole build.
    """

    def __init__(self, source: str, reason: str) -> None:
        super().__init__(f"{source}: {reason}")
        self.source = source
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Window:
    """The time span a connector is asked for, plus the AOI."""

    t0: float
    t1: float
    bbox: tuple[float, float, float, float] = BLACK_SEA_BBOX

    @property
    def is_live(self) -> bool:
        """True when this window runs up to (roughly) now."""

        return (time.time() - self.t1) <= LIVE_HORIZON_S

    @property
    def mode(self) -> str:
        return "live" if self.is_live else "archive"

    @property
    def duration_s(self) -> float:
        return max(0.0, self.t1 - self.t0)

    def contains(self, t: float) -> bool:
        return self.t0 <= t <= self.t1

    def clip(self, lat: float, lon: float) -> bool:
        lat0, lon0, lat1, lon1 = self.bbox
        return lat0 <= lat <= lat1 and lon0 <= lon <= lon1

    def to_dict(self) -> dict[str, Any]:
        return {"t0": self.t0, "t1": self.t1, "mode": self.mode, "bbox": list(self.bbox)}


@dataclass(slots=True)
class SourceReport:
    """What one connector actually managed to deliver."""

    source: str            # connector id, e.g. "aisstream"
    layer: str             # scene layer it feeds, e.g. "ais"
    mode: str              # "live" | "archive" | "unavailable"
    ok: bool
    detail: str = ""
    records: int = 0
    endpoint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "layer": self.layer,
            "mode": self.mode,
            "ok": self.ok,
            "detail": self.detail,
            "records": self.records,
            "endpoint": self.endpoint,
        }


@dataclass(slots=True)
class Provenance:
    """Per-layer record of where a scene's data actually came from.

    This is the thing that keeps build plan Section 9 honest at runtime: the
    scene can be asked which layers were real, which were archived, which
    fell back to the simulated generator, and which are simply missing.
    """

    window: Window
    reports: list[SourceReport] = field(default_factory=list)

    def add(self, report: SourceReport) -> SourceReport:
        self.reports.append(report)
        return report

    def unavailable(self, source: str, layer: str, reason: str) -> SourceReport:
        return self.add(SourceReport(source, layer, "unavailable", False, reason))

    def by_layer(self, layer: str) -> list[SourceReport]:
        return [r for r in self.reports if r.layer == layer]

    def layer_ok(self, layer: str) -> bool:
        return any(r.ok for r in self.by_layer(layer))

    @property
    def degraded_layers(self) -> list[str]:
        layers = {r.layer for r in self.reports}
        return sorted(l for l in layers if not self.layer_ok(l))

    def to_dict(self) -> dict[str, Any]:
        return {
            "window": self.window.to_dict(),
            "sources": [r.to_dict() for r in self.reports],
            "degraded_layers": self.degraded_layers,
        }

    def render(self) -> str:
        lines = [f"data provenance  ({self.window.mode} window, "
                 f"{int(self.window.t0)}..{int(self.window.t1)})"]
        for r in self.reports:
            mark = "ok  " if r.ok else "FAIL"
            lines.append(f"  [{mark}] {r.layer:<13} {r.source:<12} {r.mode:<11} "
                         f"{r.records:>6} rec  {r.detail}")
        if self.degraded_layers:
            lines.append(f"  degraded layers: {', '.join(self.degraded_layers)}")
        return "\n".join(lines)


# --------------------------------------------------------------------------
# credentials
# --------------------------------------------------------------------------

def api_key(env_name: str, source: str) -> str:
    """Read a key from the environment or refuse the layer.

    Keys are never baked in. ``aisstream.io`` and Global Fishing Watch both
    issue free ones on registration; without them those two layers degrade
    and the rest of the scene still builds.
    """

    val = os.environ.get(env_name, "").strip()
    if not val:
        raise SourceUnavailable(source, f"no API key -- set {env_name}")
    return val


# --------------------------------------------------------------------------
# HTTP + on-disk cache for archived pulls
# --------------------------------------------------------------------------

def cache_dir() -> Path:
    d = Path(os.environ.get(_CACHE_ENV, "") or _DEFAULT_CACHE)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_path(source: str, key: str, suffix: str) -> Path:
    digest = hashlib.sha256(key.encode()).hexdigest()[:20]
    return cache_dir() / f"{source}-{digest}{suffix}"


def http_get(
    source: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    cache: bool = False,
    as_text: bool = False,
) -> Any:
    """GET returning parsed JSON (or text), optionally disk-cached.

    ``cache=True`` is for archived windows only -- historical answers do not
    change, so replaying a retro case should not re-hit a public API.
    """

    key = f"{url}?{json.dumps(params or {}, sort_keys=True)}"
    path = _cache_path(source, key, ".txt" if as_text else ".json")
    if cache and path.exists():
        raw = path.read_text()
        return raw if as_text else json.loads(raw)

    try:
        import httpx
    except ImportError as exc:   # pragma: no cover - depends on install extra
        raise SourceUnavailable(source, "httpx not installed (pip install 'maritime-sa[live]')") from exc

    hdrs = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"}
    hdrs.update(headers or {})
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.get(url, params=params, headers=hdrs)
    except Exception as exc:
        raise SourceUnavailable(source, f"network error: {type(exc).__name__}: {exc}") from exc

    if resp.status_code == 401 or resp.status_code == 403:
        raise SourceUnavailable(source, f"HTTP {resp.status_code}: key rejected or not authorised")
    if resp.status_code == 404:
        raise SourceUnavailable(source, "HTTP 404: no coverage for that window")
    if resp.status_code >= 400:
        raise SourceUnavailable(source, f"HTTP {resp.status_code}: {resp.text[:160]}")

    payload = resp.text if as_text else _parse_json(source, resp)
    if cache:
        path.write_text(payload if as_text else json.dumps(payload))
    return payload


def _parse_json(source: str, resp: Any) -> Any:
    try:
        return resp.json()
    except Exception as exc:
        raise SourceUnavailable(source, f"malformed JSON: {exc}") from exc


def raw_ref(source: str, *parts: Any) -> str:
    """Stable reference from a normalised record back into its raw source.

    Feeds the forensic packager's evidence hashes, so it has to identify the
    upstream record, not just the row we built from it.
    """

    return ":".join([source, *(str(p) for p in parts)])


def http_post(
    source: str,
    url: str,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 45.0,
    cache: bool = False,
) -> Any:
    """POST returning parsed JSON, optionally disk-cached.

    Same caching rule as :func:`http_get`: only ever for archived windows,
    keyed on the request body so two different date ranges do not collide.
    """

    key = f"{url}?{json.dumps(params or {}, sort_keys=True)}#{json.dumps(json_body or {}, sort_keys=True)}"
    path = _cache_path(source, key, ".json")
    if cache and path.exists():
        return json.loads(path.read_text())

    try:
        import httpx
    except ImportError as exc:   # pragma: no cover - depends on install extra
        raise SourceUnavailable(source, "httpx not installed (pip install 'maritime-sa[live]')") from exc

    hdrs = {"User-Agent": USER_AGENT, "Content-Type": "application/json"}
    hdrs.update(headers or {})
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.post(url, json=json_body, params=params, headers=hdrs)
    except Exception as exc:
        raise SourceUnavailable(source, f"network error: {type(exc).__name__}: {exc}") from exc

    if resp.status_code in (401, 403):
        raise SourceUnavailable(source, f"HTTP {resp.status_code}: token rejected or not authorised")
    if resp.status_code >= 400:
        raise SourceUnavailable(source, f"HTTP {resp.status_code}: {resp.text[:160]}")

    payload = _parse_json(source, resp)
    if cache:
        path.write_text(json.dumps(payload))
    return payload
