"""FastAPI app (§9). Offline, deterministic; serves the demo world + a
single-file SVG frontend at /."""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse

from ..adapters.featherless import FeatherlessAdapter
from ..adapters.live import get_feed, maybe_start
from ..config import sources, weights
from ..evidence.card import CODE_VERSION
from ..validation.harness import run_validation
from ..validation.scenarios import ALL
from .world import WORLD, scenario_names

_llm = FeatherlessAdapter()
HERE = Path(__file__).parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    maybe_start()
    yield
    if (f := get_feed()) is not None:
        f.stop()


app = FastAPI(title="TRUSTLINE", version=CODE_VERSION, lifespan=lifespan)


@app.get("/api/health")
def health() -> dict:
    feed = get_feed()
    return {"ok": True, "scenario": WORLD.scenario, "window_id": WORLD.window_id,
            "at": WORLD.at.isoformat(), "weights_hash": weights().sha, "code_version": CODE_VERSION,
            "scenarios": scenario_names(), "is_golden": WORLD.is_golden, "is_live": WORLD.is_live,
            "synthetic": WORLD.scenario in ALL,
            "live_feed": feed.status() if feed is not None else None,
            "window_meta": WORLD.window_meta()}


@app.get("/api/vessels")
def vessels() -> list[dict]:
    return WORLD.vessel_summary()


@app.get("/api/vessels/{mmsi}/card")
def card(mmsi: int) -> dict:
    try:
        return WORLD.card(mmsi)
    except KeyError:
        raise HTTPException(404, "unknown mmsi")


@app.get("/api/vessels/{mmsi}/track")
def track(mmsi: int) -> dict:
    try:
        return WORLD.track(mmsi)
    except KeyError:
        raise HTTPException(404, "unknown mmsi")


@app.get("/api/vessels/{mmsi}/explain")
def explain(mmsi: int) -> dict:
    try:
        return WORLD.explanation(mmsi)
    except KeyError:
        raise HTTPException(404, "unknown mmsi")


@app.get("/api/gaps")
def gaps() -> list[dict]:
    return WORLD.gaps()


@app.get("/api/manifest")
def manifest() -> list[dict]:
    return WORLD.manifest_active()


@app.get("/api/queue")
def queue(limit: int = 20) -> dict:
    return WORLD.queue(limit)


@app.get("/api/validation/report")
def validation() -> dict:
    return run_validation().to_dict()


@app.get("/api/aoi")
def aoi_geometry() -> dict:
    from ..config import aoi as _aoi

    a = _aoi()
    feed = get_feed()
    live_bbox = None
    if feed is not None:
        (s_lat, w_lon), (n_lat, e_lon) = feed.bbox[0]
        live_bbox = [w_lon, s_lat, e_lon, n_lat]
    return {"live_bbox": live_bbox, "aoi_polygon": a.get("aoi_polygon", []),
            "corridor_centreline": a.get("corridor", {}).get("centreline", []),
            "corridor_buffer_nm": a.get("corridor", {}).get("buffer_nm"),
            "cameras": [{"id": c["id"], "lon": c["lon"], "lat": c["lat"],
                         "boresight_deg": c["boresight_deg"], "hfov_deg": c["hfov_deg"]}
                        for c in a.get("cameras", [])]}


def _polys(feat: dict):
    g = feat.get("geometry") or {}
    if g.get("type") == "Polygon":
        return [g["coordinates"]]
    if g.get("type") == "MultiPolygon":
        return g["coordinates"]
    return []


@app.get("/api/coastline")
def coastline() -> dict:
    view = None
    if WORLD.is_live and (f := get_feed()) is not None:
        (s_lat, w_lon), (n_lat, e_lon) = f.bbox[0]
        view = (w_lon, s_lat, e_lon, n_lat)
    elif WORLD.is_golden:
        bb = WORLD.window_meta().get("bbox_latlon")
        if bb:
            s_lat, w_lon, n_lat, e_lon = bb
            view = (w_lon, s_lat, e_lon, n_lat)
    if view is not None:
        w_lon, s_lat, e_lon, n_lat = view
        for p in sorted(HERE.glob("coastline_*.geojson")):
            gj = json.loads(p.read_text())
            xs = [c[0] for feat in gj["features"] for poly in _polys(feat) for ring in poly for c in ring]
            ys = [c[1] for feat in gj["features"] for poly in _polys(feat) for ring in poly for c in ring]
            if xs and min(xs) <= e_lon and max(xs) >= w_lon and min(ys) <= n_lat and max(ys) >= s_lat:
                return gj
    for cand in ("coastline_odesa.geojson", "coastline.geojson"):
        p = HERE / cand
        if p.exists():
            return json.loads(p.read_text())
    return {"type": "FeatureCollection", "features": []}


@app.get("/api/state")
def state() -> dict:
    WORLD.refresh()
    return {"health": health(), "vessels": WORLD.vessel_summary(), "queue": WORLD.queue(),
            "replay": WORLD.replay_state()}


# -- replay control (§9.4) -----------------------------------------------
@app.post("/api/replay/load")
def replay_load(scenario: str = Query(...)) -> dict:
    try:
        WORLD.load(scenario)
    except KeyError as e:
        raise HTTPException(400, f"{e}; choose from {scenario_names()}")
    return WORLD.replay_state()


@app.post("/api/replay/seek")
def replay_seek(t: str = Query(...)) -> dict:
    WORLD.seek(datetime.fromisoformat(t.replace("Z", "+00:00")))
    return WORLD.replay_state()


@app.post("/api/replay/play")
def replay_play(playing: bool = Query(True), rate: int | None = Query(None)) -> dict:
    return WORLD.play(playing, rate)


@app.post("/api/replay/tick")
def replay_tick(wall_seconds: float = Query(1.0)) -> dict:
    return {**WORLD.tick(wall_seconds), "vessels": WORLD.vessel_summary(), "queue": WORLD.queue()}


@app.get("/api/replay/state")
def replay_state() -> dict:
    return WORLD.replay_state()


@app.get("/api/replay/events")
def replay_events() -> dict:
    """Verdict-transition marks for the scrubber. Computed lazily (a full pass is
    ~17 pipeline runs) so /api/replay/load stays fast."""
    return {"events": WORLD.event_marks()}


@app.post("/api/query")
def nl_query(q: str = Query(...)) -> dict:
    return {"filter": _llm.query_to_filter(q)}


@app.get("/about/provenance")
def provenance() -> dict:
    return {
        "real": ["AIS normalization + track reconstruction", "gap classification (6 classes)",
                 "coverage model", "gpsjam interference-layer mathematics",
                 "all implausibility / character / neighborhood mathematics", "identity validation",
                 "the camera bearing-rate geometry", "the evidence ledger", "the replay scrubber",
                 "the retro-validation harness", "the UI"],
        "simulated": ["the coastal camera feed and its calibration", "injected spoofing cases",
                      "the AIS stream in every scenario", "the transit manifest (synthetic:uspa_public)",
                      "some vessel metadata"],
        "unavailable_stated_as_such": ["satellite AIS", "coastal radar", "the real caravan manifest",
                                       "live SAR tasking"],
        "sources": sources().get("sources", []),
        "recorded_windows": _recorded_windows(),
        "note": "The geometry and the statistics are real; the photons are not. "
                "Overclaiming here is a safety problem, not just a credibility one.",
    }


def _recorded_windows() -> list[dict]:
    from ..replay.golden import list_windows, window_meta

    out = []
    for w in list_windows():
        m = window_meta(w)
        out.append({"window_id": w, "source": m.get("source", "unknown"),
                    "provenance": m.get("provenance", "recorded"),
                    "n_vessels": m.get("n_vessels"),
                    "note": ("CALIBRATION ONLY — wrong sea, right format; kept out of every "
                             "validation claim (§2.5.1)") if m.get("provenance") == "calibration" else ""})
    return out


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    # never cache the shell — the demo is edited live and a stale copy in the
    # browser is indistinguishable from a broken build
    return HTMLResponse((HERE / "frontend.html").read_text(),
                        headers={"Cache-Control": "no-store, must-revalidate"})
