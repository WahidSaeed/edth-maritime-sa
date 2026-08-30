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
import threading
import time
from collections import OrderedDict
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

from .forensic import EXPORTS
from .month import (
    DAY_S,
    MONTH_END,
    MONTH_START,
    VIGNETTE_BY_ID,
    build_month_scene,
    day_for,
    month_days,
)
from .pdfcard import card_filename, card_pdf, forensic_filename, forensic_pdf
from .app6 import describe as app6_describe
from .pipeline import WatchResult, evidence_card, run_forensic, run_watch
from .scenario import (
    build_archive_scene,
    build_live_scene,
    build_watch_scene,
    historical_incident,
)
from .webmap import interference_field_geo, scene_geo, track_geo, tracks_geo, watch_scene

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

_STATE: dict[str, Any] = {}

# Scenes are expensive: a build plus a pipeline run is on the order of a
# second, dominated by run_watch rather than by I/O. The console's time
# scrubber therefore never asks for a scene per drag step -- it moves a
# playhead through one already-loaded window (see webmap.track_geo) and only
# refetches when the operator jumps to a different window. This cache exists
# for that coarse jump, and for the several endpoints one view calls at once.
# A month scrub touches thirty windows, and evicting one costs a rebuild the
# operator sees as a stall. Thirty-two holds the whole demo month.
_SCENE_CACHE_MAX = 32

# Requested instants are bucketed before they become cache keys, so a client
# that sends 1787988130 and 1787988147 shares one scene instead of building
# two nearly identical ones.
_AT_BUCKET_S = 60.0

# One scene build at a time, process-wide. Two things make an unguarded build
# actively harmful rather than merely wasteful: a build is CPU-bound pure
# Python, so several of them in the threadpool interleave under the GIL and
# each takes as many times longer as there are builds; and an HTTP client that
# gives up does not stop the build it started -- a container healthcheck that
# times out at 3 s leaves a ~1 s build running, and the next probe stacks a
# second one on it. That cascade is what turns a cold start into a minute of
# thrash. Serialising costs nothing real: parallel builds of *different*
# windows were never faster than sequential ones under the GIL, and waiters
# re-check the cache, so the loser of a race for the *same* window gets the
# winner's scene instead of building its own.
_BUILD_LOCK = threading.Lock()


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


def _source() -> str:
    return _env("MARITIME_SCENE_SOURCE", "synthetic").lower()


def _is_month() -> bool:
    return _source() == "month"


def _build_configured_bundle():
    """Build the scene the environment asks for: seeded, month, live, archived."""

    source = _source()
    manifest = _env("MARITIME_MANIFEST") or None
    if source == "live":
        return build_live_scene(listen_s=_env_float("MARITIME_SCENE_LISTEN", 120.0),
                                manifest_path=manifest)
    if source == "archive":
        at = _env("MARITIME_SCENE_AT")
        if not at:
            raise HTTPException(500, "MARITIME_SCENE_SOURCE=archive requires MARITIME_SCENE_AT")
        return build_archive_scene(at, window_s=_archive_window_s(), manifest_path=manifest)
    if source == "month":
        # The demo month's last day. Any other day is asked for by instant.
        return build_month_scene(None)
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
    if _is_month():
        # One scene per demo day: scrubbing the hours inside a day must not
        # rebuild anything, and the day is the unit a verdict belongs to.
        return day_for(at).start
    return round(float(at) / _AT_BUCKET_S) * _AT_BUCKET_S


def _cached(at: float | None = None) -> dict[str, Any] | None:
    """The cached {bundle, watch} for an instant, or None. Never builds.

    Separate from ``_entry`` because a liveness probe must be able to ask
    whether a scene is ready without becoming the thing that builds it.
    """

    key = _key(at)
    cache = _cache()
    hit = cache.get(key)
    if hit is not None:
        cache.move_to_end(key)
    return hit


def _entry(at: float | None = None) -> dict[str, Any]:
    """The cached {bundle, watch} for an instant, building it if needed.

    ``at=None`` means "the scene this deployment is configured for" -- the
    seeded scenario, or live, or the archived window named in the
    environment. Anything else is an explicit archived window ending there,
    which is what the scrubber asks for when it leaves live.
    """

    hit = _cached(at)
    if hit is not None:
        return hit

    key = _key(at)
    with _BUILD_LOCK:
        # Whoever held the lock may have been building exactly this window.
        hit = _cached(at)
        if hit is not None:
            return hit

        if key is None:
            bundle = _build_configured_bundle()
        elif _is_month():
            bundle = build_month_scene(key)
        else:
            bundle = build_archive_scene(
                key,
                window_s=_archive_window_s(),
                manifest_path=os.environ.get("MARITIME_MANIFEST") or None,
            )
        entry = {"bundle": bundle, "watch": run_watch(bundle.scene, bundle.feed)}
        cache = _cache()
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
def healthz(
    deep: bool = Query(
        False,
        description="also build the configured scene and run the pipeline; "
        "slow on a cold cache, and not what a container probe wants",
    )
) -> dict[str, Any]:
    """Liveness. Answers immediately unless asked for the scene.

    This is what the Dockerfile and compose healthchecks call, so it must
    report whether the *process* is serving, not rebuild the world: a cold
    ``run_watch`` outlasts the probe's own timeout, and the aborted probe
    leaves the build running for the next one to stack on (see
    ``_BUILD_LOCK``). ``scene_ready`` says whether the configured scene is
    already cached, and the scene fields appear once it is -- or now, at that
    cost, with ``?deep=1``.
    """

    entry = _entry() if deep else _cached()
    body: dict[str, Any] = {"ok": True, "scene_ready": entry is not None}
    if entry is None:
        return body
    w: WatchResult = entry["watch"]
    body.update(
        aoi=w.scene.aoi_name,
        contacts=len(w.scene.contacts),
        queue_len=len(w.prioritisation.queue),
        provenance=_provenance_summary(),
    )
    return body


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

    if _is_month():
        # The demo month has no store behind it: it is generated per day from
        # a seed. Reported in the same shape so the scrubber needs no special
        # case, and labelled synthetic so the console can say so.
        days = [
            {
                "day": d.date,
                "t0": d.start,
                "t1": d.end,
                "positions": 0,
                "statics": 0,
                "mmsis": 0,
                "vignette": d.vignette,
                "title": VIGNETTE_BY_ID[d.vignette].title if d.vignette else None,
            }
            for d in month_days()
        ]
        return {
            "store": "synthetic demo month (generated, not recorded)",
            "days": days,
            "t0": MONTH_START,
            "t1": MONTH_END,
            "positions": 0,
            "window_s": DAY_S,
            "live": MONTH_END,
            "scene_source": "month",
        }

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


@app.get("/demo/schedule")
def demo_schedule() -> dict[str, Any]:
    """Which vignette falls on which day of the demo month.

    Static metadata only -- what is planted where, not what the pipeline made
    of it. The verdict for a day comes from that day's own scene, because a
    headline the schedule asserted and the ledger did not produce would be
    the one thing this system is built not to do.
    """

    if not _is_month():
        raise HTTPException(409, "MARITIME_SCENE_SOURCE is not 'month'")
    out = []
    for d in month_days():
        v = VIGNETTE_BY_ID[d.vignette] if d.vignette else None
        out.append({
            "index": d.index,
            "date": d.date,
            "t0": d.start,
            "t1": d.end,
            "vignette": d.vignette,
            "title": v.title if v else None,
            "blurb": v.blurb if v else None,
            "expect": v.expect if v else None,
            "exculpatory": bool(v.exculpatory) if v else False,
        })
    return {
        "t0": MONTH_START, "t1": MONTH_END, "day_s": DAY_S,
        "days": out,
        "n_vignettes": sum(1 for d in out if d["vignette"]),
        "n_quiet": sum(1 for d in out if not d["vignette"]),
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
        "app6": app6_describe(contact, qitem is not None and qitem in w.prioritisation.queue),
        "card_text": evidence_card(w, contact_id),
    }


@app.get(
    "/contacts/{contact_id}/evidence.pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def contact_evidence_pdf(
    contact_id: str,
    at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene"),
    download: bool = Query(False, description="attachment instead of inline; the console views before it sends"),
) -> Response:
    """The same evidence card as ``/evidence``, as a one-file PDF.

    Served ``inline`` by default so the console can show it before anyone
    commits to sending it -- an escalation should be read on screen first, and
    a file that lands in Downloads unread is not a review. ``?download=1``
    switches to ``attachment``.

    Either way the filename carries the instant: an escalation that leaves the
    console has to stay pinned to the window it was computed in, and a browser
    tab titled "evidence.pdf" is not that.
    """

    w = _watch(at)
    try:
        pdf = card_pdf(w, contact_id)
    except KeyError:
        raise HTTPException(404, f"unknown contact {contact_id}") from None
    disposition = "attachment" if download else "inline"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="{card_filename(w, contact_id)}"',
            # The card is a verdict about one instant, not a document that
            # ages well. Nothing downstream may serve a stale copy of it.
            "Cache-Control": "no-store",
        },
    )


@app.get("/interference")
def interference(lat: float, lon: float, t: float | None = None, at: float | None = Query(None, description="epoch seconds; omit for the live/configured scene")) -> dict[str, Any]:
    w = _watch(at)
    when = t if t is not None else w.scene.now
    return w.scene.interference.sample(lat, lon, when).to_dict()


@app.get(
    "/forensic/incident.pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def forensic_incident_pdf(
    export: str = Query("summary", description=f"one of: {', '.join(sorted(EXPORTS))}"),
    download: bool = Query(False, description="attachment instead of inline"),
) -> Response:
    """One forensic export shape as a report.

    Inline by default, like the evidence card: a package addressed to an
    insurer or a flag state is reviewed before it is sent, and a file that
    lands unread in Downloads is not a review.
    """

    if export not in EXPORTS:
        raise HTTPException(400, f"unknown export shape {export!r}; choose from {sorted(EXPORTS)}")
    scene, incident, s1 = _forensic_inputs()
    pkg = run_forensic(scene, incident, s1)

    # The same bounded-LLM brief the evidence card carries, over the package's
    # own findings. Falls back to a template with no key.
    narrative = None
    try:
        from .narrative import forensic_brief

        narrative = forensic_brief(pkg, export)
    except Exception:
        narrative = None

    pdf = forensic_pdf(pkg, export, narrative=narrative)
    disposition = "attachment" if download else "inline"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="{forensic_filename(pkg, export)}"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/forensic/incident")
def forensic_incident(export: str | None = None) -> dict[str, Any]:
    scene, incident, s1 = _forensic_inputs()
    pkg = run_forensic(scene, incident, s1)
    if export:
        if export not in EXPORTS:
            raise HTTPException(400, f"unknown export shape {export!r}; choose from {sorted(EXPORTS)}")
        return {"export": export, "document": EXPORTS[export](pkg), "signature_valid": pkg.verify()}
    return {"package": pkg.to_dict(), "signature_valid": pkg.verify(), "exports": sorted(EXPORTS)}
