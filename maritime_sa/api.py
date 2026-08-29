"""FastAPI surface for watch mode and forensic mode.

Demo profile (build plan Section 5): this API plus a static frontend on
Vercel, workers local. Field profile: the same app in one container, offline.
The seeded scenario is built lazily on first request so every endpoint works
with no external dependency and no startup hook.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .forensic import EXPORTS
from .pipeline import WatchResult, evidence_card, run_forensic, run_watch
from .scenario import build_watch_scene, historical_incident
from .webmap import interference_field_geo, scene_geo, track_geo, watch_scene

app = FastAPI(
    title="Maritime SA -- Greater Odesa approaches",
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


def _watch() -> WatchResult:
    if "watch" not in _STATE:
        bundle = build_watch_scene()
        _STATE["bundle"] = bundle
        _STATE["watch"] = run_watch(bundle.scene, bundle.feed)
    return _STATE["watch"]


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
    }


@app.get("/watch/queue")
def watch_queue(top: int = 10) -> dict[str, Any]:
    w = _watch()
    return {
        "now": w.scene.now,
        "aoi": w.scene.aoi_name,
        "queue": [q.to_dict() for q in w.prioritisation.queue[:top]],
        "monitoring": [q.to_dict() for q in w.prioritisation.monitoring],
        "suppressed": [q.to_dict() for q in w.prioritisation.suppressed],
    }


@app.get("/watch/contacts")
def watch_contacts() -> dict[str, Any]:
    w = _watch()
    return {"contacts": [c.to_dict() for c in w.scene.contacts]}


@app.get("/watch/scene")
def watch_scene_endpoint() -> dict[str, Any]:
    """Contacts joined to their queue verdict + indicators -- one call for the map."""

    return watch_scene(_watch())


@app.get("/scene/geo")
def scene_geo_endpoint() -> dict[str, Any]:
    """Static AOI geometry (corridor, zones, cameras, ports) as GeoJSON."""

    return scene_geo(_watch().scene)


@app.get("/interference/field")
def interference_field_endpoint(step_deg: float = 0.1, t: float | None = None) -> dict[str, Any]:
    """Ambient GNSS interference field sampled over the AOI as a GeoJSON grid."""

    return interference_field_geo(_watch().scene, step_deg=step_deg, t=t)


@app.get("/contacts/{contact_id}/track")
def contact_track(contact_id: str) -> dict[str, Any]:
    """Track history + classified gap segments for one contact, as GeoJSON."""

    geo = track_geo(_watch().scene, contact_id)
    if geo is None:
        raise HTTPException(404, f"no track for contact {contact_id}")
    return geo


@app.get("/contacts/{contact_id}/evidence")
def contact_evidence(contact_id: str) -> dict[str, Any]:
    w = _watch()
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
def interference(lat: float, lon: float, t: float | None = None) -> dict[str, Any]:
    w = _watch()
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
