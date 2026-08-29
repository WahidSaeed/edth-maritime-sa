"""The GeoJSON adapters that feed the MapLibre frontend."""

from __future__ import annotations

from maritime_sa.pipeline import run_watch
from maritime_sa.scenario import build_watch_scene
from maritime_sa.webmap import (
    interference_field_geo,
    scene_geo,
    track_geo,
    watch_scene,
)


def _result():
    bundle = build_watch_scene()
    return bundle, run_watch(bundle.scene, bundle.feed)


def test_scene_geo_is_tagged_featurecollection():
    _, result = _result()
    fc = scene_geo(result.scene)
    assert fc["type"] == "FeatureCollection"
    layers = {f["properties"]["layer"] for f in fc["features"]}
    assert {"corridor", "zone", "protected_asset", "camera", "camera_fov", "port"} <= layers
    # ODESA-SW-01 stays the first corridor; GeoJSON order is [lon, lat],
    # its NE end is ~31E / ~46.6N
    corridor = next(f for f in fc["features"] if f["properties"]["layer"] == "corridor")
    assert corridor["properties"]["corridor_id"] == "ODESA-SW-01"
    lon, lat = corridor["geometry"]["coordinates"][0]
    assert 29.0 < lon < 32.0 and 45.0 < lat < 47.0
    # focus_bbox now spans the basin: the Odesa shelf (~28.6E) out to the
    # Caucasus/Georgian lanes (~41E)
    fx = fc["properties"]["focus_bbox"]
    assert 28.0 < fx[0] < 30.0 and fx[2] > 36.0


def test_watch_scene_joins_queue_verdict_to_every_contact():
    _, result = _result()
    ws = watch_scene(result)
    ids = {c.contact_id for c in result.scene.contacts}
    assert {c["contact_id"] for c in ws["contacts"]} == ids
    statuses = {c["status"] for c in ws["contacts"]}
    assert statuses <= {"queue", "monitoring", "suppressed", "none"}
    fast = next(c for c in ws["contacts"] if c["contact_id"] == "EO-FAST-01")
    assert fast["status"] == "queue"
    assert fast["queue"]["rank"] == 1


def test_track_geo_present_for_ais_contacts_and_absent_for_eo_only():
    _, result = _result()
    assert track_geo(result.scene, "EO-FAST-01") is None
    geo = track_geo(result.scene, "AIS-636020115")
    assert geo is not None
    layers = [f["properties"]["layer"] for f in geo["features"]]
    assert layers.count("track") == 1


def test_interference_field_only_emits_cells_with_signal():
    _, result = _result()
    fc = interference_field_geo(result.scene)
    assert fc["features"]
    assert all(f["properties"]["mean"] >= 0.2 for f in fc["features"])
    assert any(f["properties"]["present"] for f in fc["features"])
