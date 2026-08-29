"""Time-travel replay: the store's extent, the ``at`` parameter, the playhead.

Covers the three things the console's time scrubber depends on, each of which
fails silently rather than loudly if it regresses:

* an explicitly named instant replays the *store*, even when that instant is
  inside the six-hour live horizon;
* the track GeoJSON carries a time per vertex, in step with the coordinates;
* ``/replay/coverage`` reports the store's real extent, not just row counts.
"""

from __future__ import annotations

import math
import time

import pytest

from maritime_sa.ais import AisFeed, AisPositionReport, AisStaticReport
from maritime_sa.pipeline import run_watch
from maritime_sa.scenario import build_archive_scene, build_watch_scene
from maritime_sa.sources import ais_store
from maritime_sa.sources.base import Window
from maritime_sa.webmap import track_geo, tracks_geo


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("MARITIME_CACHE_DIR", str(tmp_path / "cache"))
    for var in ("AISSTREAM_API_KEY", "GFW_API_TOKEN", "MARITIME_MANIFEST"):
        monkeypatch.delenv(var, raising=False)


def _seed(hours: float = 4.0, mmsi: int = 271000101) -> tuple[float, float]:
    """Record a straight-line transit ending now. Returns (t0, t1)."""

    t1 = time.time()
    t0 = t1 - hours * 3600
    lat, lon, cog, sog = 44.2, 33.1, 48.0, 11.5
    n = int(hours * 60)
    positions = [
        AisPositionReport(
            mmsi=mmsi,
            t=t0 + i * 60,
            lat=lat + (i / 600.0) * math.cos(math.radians(cog)),
            lon=lon + (i / 600.0) * math.sin(math.radians(cog)),
            sog_kn=sog,
            cog_deg=cog,
            heading_deg=cog,
            utc_second=i % 60,
            receiver_id="test",
        )
        for i in range(n)
    ]
    ais_store.record(
        AisFeed(positions=positions, statics=[AisStaticReport(mmsi=mmsi, t=t0, name="TEST")]),
        source="test",
    )
    return t0, t1


# --------------------------------------------------------------------------
# the live-horizon override
# --------------------------------------------------------------------------

def test_replay_window_is_never_live_however_recent():
    """A named instant means "what was recorded then", not "what is happening".

    Without this the scrubber cannot show the last few hours at all: the
    six-hour live horizon would route every recent window to the AIS stream
    and label the present moment with a past timestamp.
    """

    now = time.time()
    assert Window(now - 600, now).is_live is True
    assert Window(now - 600, now, replay=True).is_live is False
    assert Window(now - 600, now, replay=True).mode == "archive"


def test_archive_scene_reads_the_store_for_an_instant_inside_the_live_horizon():
    t0, t1 = _seed(hours=4.0)
    at = t1 - 3600           # one hour ago: well inside LIVE_HORIZON_S
    bundle = build_archive_scene(at, window_s=3 * 3600)

    assert bundle.provenance is not None
    assert bundle.provenance.window.mode == "archive"
    ais = [r for r in bundle.provenance.reports if r.layer == "ais"]
    assert [r.source for r in ais] == ["ais_store"], "must replay, not re-open the stream"
    assert ais[0].ok and ais[0].records > 0
    assert bundle.scene.contacts, "recorded transit should produce a contact"


# --------------------------------------------------------------------------
# store extent
# --------------------------------------------------------------------------

def test_spans_reports_real_bounds_not_just_row_counts():
    t0, t1 = _seed(hours=4.0)
    spans = ais_store.spans()
    assert len(spans) >= 1
    total = sum(s["positions"] for s in spans)
    assert total == sum(n for _, n in ais_store.coverage()) - 1  # minus the static row

    lo = min(s["t0"] for s in spans)
    hi = max(s["t1"] for s in spans)
    # the reported extent is the traffic's, and sits inside what we recorded
    assert t0 - 1 <= lo <= hi <= t1 + 1
    assert hi - lo > 3 * 3600, "four hours of fixes should report ~4 h of extent"


def test_spans_is_empty_and_harmless_on_an_empty_store():
    assert ais_store.spans() == []


# --------------------------------------------------------------------------
# per-vertex times: what the client scrubs through
# --------------------------------------------------------------------------

def test_track_geo_times_are_parallel_to_coordinates_and_ascending():
    bundle = build_watch_scene()
    cid = next(c.contact_id for c in bundle.scene.contacts if c.track is not None)
    fc = track_geo(bundle.scene, cid)
    assert fc is not None
    line = fc["features"][0]
    props = line["properties"]

    n = len(line["geometry"]["coordinates"])
    for key in ("times", "cogs", "derived_cogs", "sources"):
        assert len(props[key]) == n, f"{key} must stay in step with the coordinates"
    assert props["times"] == sorted(props["times"])
    assert props["t_start"] == props["times"][0]
    assert props["t_end"] == props["times"][-1]


def test_tracks_geo_carries_every_tracked_contact_and_its_extent():
    bundle = build_watch_scene()
    fc = tracks_geo(bundle.scene)

    lines = [f for f in fc["features"] if f["properties"]["layer"] == "track"]
    expected = [c.contact_id for c in bundle.scene.contacts if c.track is not None]
    assert {f["properties"]["contact_id"] for f in lines} == set(expected)

    assert fc["properties"]["t_start"] == min(f["properties"]["t_start"] for f in lines)
    assert fc["properties"]["t_end"] == max(f["properties"]["t_end"] for f in lines)


def test_track_gaps_carry_the_window_they_opened_in():
    """A gap the client cannot place in time cannot be revealed at the right
    moment, so it would have to be drawn from t=0 -- claiming the operator
    knew about a silence before it happened."""

    bundle = build_watch_scene()
    result = run_watch(bundle.scene, bundle.feed)
    fc = tracks_geo(result.scene)
    gaps = [f for f in fc["features"] if f["properties"]["layer"] == "track_gap"]
    if not gaps:
        pytest.skip("seeded scenario produced no gaps")
    for g in gaps:
        assert g["properties"]["t_start"] < g["properties"]["t_end"]


# --------------------------------------------------------------------------
# the API surface the console calls
# --------------------------------------------------------------------------

def _client():
    from fastapi.testclient import TestClient

    from maritime_sa import api

    api._STATE.clear()
    return TestClient(api.app)


def test_coverage_endpoint_reports_an_empty_store_as_empty_not_as_a_range():
    r = _client().get("/replay/coverage")
    assert r.status_code == 200
    body = r.json()
    assert body["days"] == [] and body["t0"] is None and body["t1"] is None
    assert body["positions"] == 0


def test_coverage_endpoint_reports_a_populated_store():
    t0, t1 = _seed(hours=4.0)
    body = _client().get("/replay/coverage").json()
    assert body["positions"] > 0
    assert body["t0"] is not None and body["t1"] > body["t0"]
    assert body["live"] >= t1


def test_at_parameter_serves_an_archived_scene_without_disturbing_the_live_one():
    t0, t1 = _seed(hours=4.0)
    c = _client()

    live = c.get("/watch/scene").json()
    at = t1 - 3600
    replayed = c.get(f"/watch/scene?at={at}").json()

    assert replayed["now"] != live["now"]
    assert c.get(f"/provenance?at={at}").json()["mode"] == "archive"
    # the configured scene is still the configured scene afterwards
    assert c.get("/watch/scene").json()["now"] == live["now"]


def test_nearby_instants_share_one_cached_scene():
    """Bucketing is what keeps a scrubber release from rebuilding a scene for
    every pixel it passed through."""

    from maritime_sa import api

    t0, t1 = _seed(hours=4.0)
    c = _client()
    at = t1 - 3600

    first = c.get(f"/watch/scene?at={at}").json()
    second = c.get(f"/watch/scene?at={at + 7}").json()
    assert first["now"] == second["now"]
    assert len(api._STATE["scenes"]) == 1, "two instants in one bucket must share a scene"

    # far enough apart to land in a different bucket
    c.get(f"/watch/scene?at={at - 600}")
    assert len(api._STATE["scenes"]) == 2

    # and the configured scene is a cache entry of its own, never evicted
    c.get("/watch/scene")
    assert None in api._STATE["scenes"]


def test_tracks_endpoint_returns_times_for_every_track():
    t0, t1 = _seed(hours=4.0)
    body = _client().get(f"/tracks?at={t1 - 3600}").json()
    lines = [f for f in body["features"] if f["properties"]["layer"] == "track"]
    assert lines, "a recorded transit should yield a track"
    for f in lines:
        assert len(f["properties"]["times"]) == len(f["geometry"]["coordinates"])
    assert body["properties"]["t_end"] >= body["properties"]["t_start"]
