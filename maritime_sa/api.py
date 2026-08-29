"""FastAPI surface for watch mode and forensic mode.

Demo profile (build plan Section 5): this API plus a static frontend on
Vercel, workers local. Field profile: the same app in one container, offline.
The scene is built lazily on first request so every endpoint works with no
external dependency and no startup hook.

Which scene it builds is configuration, not a code path:

    MARITIME_SCENE_SOURCE = synthetic (default) | live | archive
    MARITIME_SCENE_AT     = ISO-8601 instant the archived window ends at
    MARITIME_SCENE_WINDOW = archived window length in seconds (default 6h)
    MARITIME_SCENE_LISTEN = seconds to hold the live AIS stream (default 120)
    MARITIME_MANIFEST     = path to the declared-transit JSON

The default stays synthetic so a fresh deployment answers every endpoint
offline. In the two real modes ``GET /provenance`` reports which layers were
actually fetched and which degraded, and every scene payload carries the
same summary -- a client must be able to tell a thin real picture from a
complete simulated one.
"""

from __future__ import annotations

import os
import time
from collections import OrderedDict
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from .forensic import EXPORTS
from .pipeline import WatchResult, evidence_card, run_forensic, run_watch
from .scenario import (
    build_archive_scene,
    build_live_scene,
    build_watch_scene,
    historical_incident,
)
from .webmap import interference_field_geo, scene_geo, track_geo, tracks_geo, watch_scene
from .edge_node.api import router as edge_node_router

app = FastAPI(
    title="Maritime SA -- Black Sea",
    version="0.1.0",
    description="Ranked contacts of concern + evidence cards + forensic packages. "
    "Classifies and prioritises only; no engagement interface (build plan Section 11).",
)

# The Next.js / MapLibre frontend (build plan Section 5) is served from a
# different origin in the demo profile. Allow it; everything here is read-only.
_ALLOW_ORIGINS = os.environ.get(
    "MARITIME_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
).split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _ALLOW_ORIGINS if o.strip()],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)
app.include_router(edge_node_router, prefix="/api/v1")

_STATE: dict[str, Any] = {}

# Scenes are expensive: a build plus a pipeline run is on the order of a
# second, dominated by run_watch rather than by I/O. The console's time
# scrubber therefore never asks for a scene per drag step -- it moves a
# playhead through one already-loaded window (see webmap.track_geo) and only
# refetches when the operator jumps to a different window. This cache exists
# for that coarse jump, and for the several endpoints one view calls at once.
_SCENE_CACHE_MAX = 8

# Requested instants are bucketed before they become cache keys, so a client
# that sends 1787988130 and 1787988147 shares one scene instead of building
# two nearly identical ones.
_AT_BUCKET_S = 60.0


def _env(name: str, default: str = "") -> str:
    """An env var that is *set but blank* means "unset".

    `.env.example` ships the optional knobs as bare `NAME=`, so `os.environ.get`
    returns "" rather than falling back to its default -- following the
    documented setup would otherwise crash on `float("")`.
    """
    return (os.environ.get(name) or "").strip() or default


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        raise HTTPException(500, f"{name}={raw!r} is not a number")


def _archive_window_s() -> float:
    return _env_float("MARITIME_SCENE_WINDOW", 6 * 3600)


def _build_configured_bundle():
    """Build the scene the environment asks for: seeded, live, or archived."""

    source = _env("MARITIME_SCENE_SOURCE", "synthetic").lower()
    manifest = _env("MARITIME_MANIFEST") or None
    if source == "live":
        return build_live_scene(listen_s=_env_float("MARITIME_SCENE_LISTEN", 120.0),
                                manifest_path=manifest)
    if source == "archive":
        at = _env("MARITIME_SCENE_AT")
        if not at:
            raise HTTPException(500, "MARITIME_SCENE_SOURCE=archive requires MARITIME_SCENE_AT")
        return build_archive_scene(at, window_s=_archive_window_s(), manifest_path=manifest)
    if source != "synthetic":
        raise HTTPException(500, f"unknown MARITIME_SCENE_SOURCE {source!r}")
    return build_watch_scene()


def _cache() -> "OrderedDict[float | None, dict[str, Any]]":
    if "scenes" not in _STATE:
        _STATE["scenes"] = OrderedDict()
    return _STATE["scenes"]


def _key(at: float | None) -> float | None:
    """Bucket a requested instant so near-identical asks share one scene."""

    if at is None:
        return None
    return round(float(at) / _AT_BUCKET_S) * _AT_BUCKET_S


def _entry(at: float | None = None) -> dict[str, Any]:
    """The cached {bundle, watch} for an instant, building it if needed.

    ``at=None`` means "the scene this deployment is configured for" -- the
    seeded scenario, or live, or the archived window named in the
    environment. Anything else is an explicit archived window ending there,
    which is what the scrubber asks for when it leaves live.
    """

    key = _key(at)
    cache = _cache()
    hit = cache.get(key)
    if hit is not None:
        cache.move_to_end(key)
        return hit

    if key is None:
        bundle = _build_configured_bundle()
    else:
        bundle = build_archive_scene(
            key,
            window_s=_archive_window_s(),
            manifest_path=os.environ.get("MARITIME_MANIFEST") or None,
        )
    entry = {"bundle": bundle, "watch": run_watch(bundle.scene, bundle.feed)}
    cache[key] = entry
    cache.move_to_end(key)
    while len(cache) > _SCENE_CACHE_MAX:
        # Evict least-recently-used, but never the configured/live scene:
        # that is the one the console returns to when the scrubber reaches
        # the end, and rebuilding it can mean re-opening the AIS stream.
        stale = next((k for k in cache if k is not None), None)
        if stale is None:
            break
        cache.pop(stale)
    return entry


def _bundle(at: float | None = None):
    return _entry(at)["bundle"]


def _watch(at: float | None = None) -> WatchResult:
    return _entry(at)["watch"]


def _provenance_summary(at: float | None = None) -> dict[str, Any]:
    """Per-layer data provenance, in the shape every scene payload carries.

    For the seeded scenario this says so plainly rather than omitting the
    field, so a client never has to infer "simulated" from a missing key.
    """

    bundle = _bundle(at)
    if bundle.provenance is None:
        return {
            "mode": "synthetic",
            "real": False,
            "detail": "seeded offline scenario (build plan Sections 7 and 9)",
            "degraded_layers": [],
        }
    prov = bundle.provenance.to_dict()
    prov["mode"] = bundle.provenance.window.mode
    prov["real"] = True
    return prov


def _forensic_inputs():
    if "incident" not in _STATE:
        scene, incident, s1 = historical_incident()
        _STATE["forensic_scene"] = scene
        _STATE["incident"] = incident
        _STATE["s1"] = s1
    return _STATE["forensic_scene"], _STATE["incident"], _STATE["s1"]


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    w = _watch()
    return {
        "ok": True,
        "aoi": w.scene.aoi_name,
        "contacts": len(w.scene.contacts),
        "queue_len": len(w.prioritisation.queue),
        "provenance": _provenance_summary(),
    }


@app.get("/provenance")
def provenance(at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene")) -> dict[str, Any]:
    """Where this scene's data came from, layer by layer.

    Build plan Section 9 ("real vs simulated -- disclose plainly") as an
    endpoint: which layers are live, which are archived, which degraded and
    why. A client showing a clear sea must be able to check whether the
    sensors were actually looking.
    """

    return _provenance_summary(at)


@app.get("/replay/coverage")
def replay_coverage() -> dict[str, Any]:
    """What the replay store actually holds -- the scrubber's real domain.

    The store is whatever this system heard while it was running (no free API
    serves historical Black Sea AIS), so it is sparse and unevenly spaced.
    Each entry is one recorded day with its true first and last position
    timestamp, and the client is expected to draw them as islands rather than
    interpolate a smooth timeline between them: a continuous-looking bar over
    days nobody recorded would imply observation that never happened.

    ``live`` is the instant the console returns to at the right-hand end.
    """

    from .sources import ais_store

    spans = ais_store.spans()
    return {
        "store": str(ais_store.store_dir()),
        "days": spans,
        "t0": min((d["t0"] for d in spans), default=None),
        "t1": max((d["t1"] for d in spans), default=None),
        "positions": sum(d["positions"] for d in spans),
        "window_s": _archive_window_s(),
        "live": time.time(),
        "scene_source": os.environ.get("MARITIME_SCENE_SOURCE", "synthetic").strip().lower(),
    }


@app.post("/scene/refresh")
def scene_refresh(at: float | None = Query(None)) -> dict[str, Any]:
    """Rebuild the scene from its configured source.

    In live mode this pulls a fresh window (and holds the AIS stream open
    for MARITIME_SCENE_LISTEN seconds, so it is not a cheap call). For the
    seeded scenario it is a no-op rebuild.
    """

    _STATE.clear()
    w = _watch(at)
    return {
        "ok": True,
        "now": w.scene.now,
        "contacts": len(w.scene.contacts),
        "queue_len": len(w.prioritisation.queue),
        "provenance": _provenance_summary(at),
    }


@app.get("/events/derived")
def derived_events(at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene")) -> dict[str, Any]:
    """AIS-derived events (GFW encounters, gaps, loitering, port visits).

    Corroboration only -- these come from somebody else's model and carry no
    ledger weight of their own. Empty for the seeded scenario.
    """

    bundle = _bundle(at)
    return {"events": [e.to_dict() for e in bundle.derived_events]}


@app.get("/watch/queue")
def watch_queue(top: int = 10, at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene")) -> dict[str, Any]:
    w = _watch(at)
    return {
        "now": w.scene.now,
        "aoi": w.scene.aoi_name,
        "provenance": _provenance_summary(at),
        "queue": [q.to_dict() for q in w.prioritisation.queue[:top]],
        "monitoring": [q.to_dict() for q in w.prioritisation.monitoring],
        "suppressed": [q.to_dict() for q in w.prioritisation.suppressed],
    }


@app.get("/watch/contacts")
def watch_contacts(at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene")) -> dict[str, Any]:
    w = _watch(at)
    return {"contacts": [c.to_dict() for c in w.scene.contacts]}


@app.get("/watch/scene")
def watch_scene_endpoint(at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene")) -> dict[str, Any]:
    """Contacts joined to their queue verdict + indicators -- one call for the map."""

    return watch_scene(_watch(at))


@app.get("/scene/geo")
def scene_geo_endpoint(at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene")) -> dict[str, Any]:
    """Static AOI geometry (corridor, zones, cameras, ports) as GeoJSON."""

    return scene_geo(_watch(at).scene)


@app.get("/interference/field")
def interference_field_endpoint(
    step_deg: float = 0.1, t: float | None = None, at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene")
) -> dict[str, Any]:
    """Ambient GNSS interference field sampled over the AOI as a GeoJSON grid."""

    return interference_field_geo(_watch(at).scene, step_deg=step_deg, t=t)


@app.get("/contacts/{contact_id}/track")
def contact_track(contact_id: str, at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene")) -> dict[str, Any]:
    """Track history + classified gap segments for one contact, as GeoJSON."""

    geo = track_geo(_watch(at).scene, contact_id)
    if geo is None:
        raise HTTPException(404, f"no track for contact {contact_id}")
    return geo


@app.get("/tracks")
def all_tracks(at: float | None = Query(None)) -> dict[str, Any]:
    """Every track in the window, with per-vertex times -- the scrubber's data.

    Fetched once per window, then filtered client-side as the playhead moves.
    """

    return tracks_geo(_watch(at).scene)


@app.get("/contacts/{contact_id}/evidence")
def contact_evidence(contact_id: str, at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene")) -> dict[str, Any]:
    w = _watch(at)
    contact = w.scene.contact(contact_id)
    if contact is None:
        raise HTTPException(404, f"unknown contact {contact_id}")
    qitem = next(
        (
            q
            for q in w.prioritisation.queue
            + w.prioritisation.monitoring
            + w.prioritisation.suppressed
            if q.contact_id == contact_id
        ),
        None,
    )
    return {
        "contact": contact.to_dict(),
        "queue_item": None if qitem is None else qitem.to_dict(),
        "gnss": None if contact_id not in w.gnss else w.gnss[contact_id].to_dict(),
        "indicators": [i.to_dict() for i in w.indicators if i.contact_id == contact_id],
        "card_text": evidence_card(w, contact_id),
    }


@app.get("/interference")
def interference(lat: float, lon: float, t: float | None = None, at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene")) -> dict[str, Any]:
    w = _watch(at)
    when = t if t is not None else w.scene.now
    return w.scene.interference.sample(lat, lon, when).to_dict()


@app.post("/forensic/incident")
def forensic_incident(export: str | None = None) -> dict[str, Any]:
    scene, incident, s1 = _forensic_inputs()
    pkg = run_forensic(scene, incident, s1)
    if export:
        if export not in EXPORTS:
            raise HTTPException(400, f"unknown export shape {export!r}; choose from {sorted(EXPORTS)}")
        return {"export": export, "document": EXPORTS[export](pkg), "signature_valid": pkg.verify()}
    return {"package": pkg.to_dict(), "signature_valid": pkg.verify(), "exports": sorted(EXPORTS)}
