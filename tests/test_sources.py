"""Connector and real-scene tests.

Everything here runs offline. The connectors' normalisers are tested against
recorded upstream shapes, the degradation path is tested by making every
connector refuse, and the archive replay is tested end to end through a
temporary store. Tests that actually hit a public API are marked
``network`` and deselected with ``-m 'not network'``.
"""

from __future__ import annotations

import dataclasses
import json
import time

import pytest

from maritime_sa.ais import AisFeed, AisPositionReport, AisStaticReport, EpfsStatus
from maritime_sa.pipeline import run_watch
from maritime_sa.scenario import (
    _is_night,
    _solar_elevation_deg,
    build_archive_scene,
    build_real_scene,
    build_watch_scene,
)
from maritime_sa.sources import ais_store, aisstream, gfw, manifest_file, openmeteo
from maritime_sa.sources.base import Provenance, SourceReport, SourceUnavailable, Window


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    """Never touch the user's real cache or AIS store from a test."""

    monkeypatch.setenv("MARITIME_CACHE_DIR", str(tmp_path / "cache"))
    for var in ("AISSTREAM_API_KEY", "GFW_API_TOKEN", "MARITIME_MANIFEST"):
        monkeypatch.delenv(var, raising=False)


# --------------------------------------------------------------------------
# Window: the live-vs-archive decision every connector branches on
# --------------------------------------------------------------------------

def test_window_classifies_live_and_archive():
    now = time.time()
    assert Window(now - 600, now).is_live
    assert Window(now - 600, now).mode == "live"
    archived = Window(now - 86400 * 30 - 3600, now - 86400 * 30)
    assert not archived.is_live
    assert archived.mode == "archive"


def test_window_clips_to_the_basin():
    w = Window(0, 1)
    assert w.clip(45.9, 30.6)          # NW shelf
    assert not w.clip(59.3, 18.0)      # Stockholm: outside the AOI


# --------------------------------------------------------------------------
# Provenance: the runtime half of build plan Section 9
# --------------------------------------------------------------------------

def test_provenance_tracks_degraded_layers():
    prov = Provenance(window=Window(0, 1))
    prov.unavailable("aisstream", "ais", "no key")
    prov.add(SourceReport("adsb.lol", "interference", "live", True, "fine", 10, "x"))
    assert prov.degraded_layers == ["ais"]
    assert prov.layer_ok("interference")
    assert not prov.layer_ok("ais")
    assert "no key" in prov.render()


# --------------------------------------------------------------------------
# aisstream normalisers -- against the documented upstream message shape
# --------------------------------------------------------------------------

def test_aisstream_preserves_the_epfs_confession():
    """UTC-second 60..63 is the jamming exculpation; it must survive ingest."""

    rec = aisstream._norm_position(
        {"UserID": 1, "Latitude": 46.0, "Longitude": 30.9, "Sog": 11.2, "Cog": 240.0,
         "Timestamp": 62, "PositionAccuracy": False, "Raim": False, "NavigationalStatus": 0},
        {"MMSI": 273345001, "time_utc": "2026-08-29 06:31:02.123456789 +0000 UTC"},
    )
    assert rec.utc_second == 62
    assert rec.epfs is EpfsStatus.DEAD_RECKONING
    assert rec.position_accuracy is False
    assert rec.t == 1787985062.0          # Go-format timestamp parsed, not now()
    assert rec.raw_ref.startswith("aisstream:273345001:")


def test_aisstream_maps_no_data_sentinels_to_none():
    rec = aisstream._norm_position(
        {"UserID": 1, "Latitude": 46.0, "Longitude": 30.9,
         "Sog": 102.3, "Cog": 360.0, "TrueHeading": 511, "RateOfTurn": -128},
        {"MMSI": 1, "time_utc": ""},
    )
    assert rec.sog_kn is None and rec.cog_deg is None
    assert rec.heading_deg is None and rec.rot_deg_min is None


def test_aisstream_static_gives_hull_dimensions():
    rec = aisstream._norm_static(
        {"ImoNumber": 9411010, "Name": "MV KATERYNA ",
         "Dimension": {"A": 114, "B": 76, "C": 16, "D": 16}, "Destination": "CONSTANTA"},
        {"MMSI": 636020115, "time_utc": "2026-08-29 06:31:02 +0000 UTC"},
    )
    assert rec.name == "MV KATERYNA" and rec.imo == 9411010
    assert rec.loa_m == 190 and rec.beam_m == 32


def test_aisstream_refuses_archived_windows():
    with pytest.raises(SourceUnavailable, match="no history endpoint"):
        aisstream.fetch(Window(0, 1000))


# --------------------------------------------------------------------------
# the replay store: how archived AIS is actually served
# --------------------------------------------------------------------------

def _sample_feed(t0: float, n: int = 12) -> AisFeed:
    return AisFeed(
        positions=[
            AisPositionReport(mmsi=273345001, t=t0 + i * 60, lat=46.0 + i * 0.002, lon=30.9,
                              sog_kn=11.0, cog_deg=240.0, utc_second=62,
                              position_accuracy=False, raw_ref=f"aisstream:273345001:{i}")
            for i in range(n)
        ],
        statics=[AisStaticReport(mmsi=273345001, t=t0, imo=9411010, name="MV TEST",
                                 to_bow_m=114, to_stern_m=76)],
    )


def test_ais_store_round_trips_every_field_the_ledger_needs():
    t0 = time.time() - 86400 * 3
    ais_store.record(_sample_feed(t0))
    back, report = ais_store.fetch(Window(t0 - 60, t0 + 3600))

    assert report.mode == "archive" and report.ok
    assert len(back.positions) == 12
    first = back.positions[0]
    assert first.epfs is EpfsStatus.DEAD_RECKONING
    assert first.position_accuracy is False
    assert first.raw_ref == "aisstream:273345001:0"
    assert back.static_by_mmsi()[273345001].loa_m == 190


def test_ais_store_reports_missing_coverage_rather_than_a_clean_sea():
    """A window we never recorded must not read as 'nothing was out there'."""

    with pytest.raises(SourceUnavailable, match="no recorded coverage"):
        ais_store.fetch(Window(time.time() - 86400 * 400, time.time() - 86400 * 399))


def test_ais_store_excludes_positions_outside_the_window():
    t0 = time.time() - 86400 * 3
    ais_store.record(_sample_feed(t0, n=12))
    back, _ = ais_store.fetch(Window(t0, t0 + 5 * 60))
    assert [p.t for p in back.positions] == [t0 + i * 60 for i in range(6)]


# --------------------------------------------------------------------------
# Open-Meteo: the convention conversion that would flip a drift prediction
# --------------------------------------------------------------------------

def test_wind_direction_converts_from_meteorological_to_towards():
    # meteorological "from 0 deg" (a northerly) blows towards 180 deg
    assert openmeteo._to_towards(0.0) == 180.0
    assert openmeteo._to_towards(270.0) == 90.0
    assert openmeteo._to_towards(180.0) == 0.0


# --------------------------------------------------------------------------
# manifest: supplied by the operator, never reconstructed from AIS
# --------------------------------------------------------------------------

def test_manifest_file_loads_and_filters_to_the_window(tmp_path):
    now = time.time()
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"transits": [
        {"transit_id": "CRV-2601", "mmsi": 636020115, "imo": 9411010,
         "vessel_name": "MV KATERYNA", "origin_port": "Pivdennyi", "dest_port": "Constanta",
         "etd": now - 3600, "eta": now + 6 * 3600, "laden": True, "crew": 21},
        {"transit_id": "OLD-0001", "mmsi": 111111111, "vessel_name": "MV LAST MONTH",
         "origin_port": "Odesa", "dest_port": "Varna",
         "etd": now - 86400 * 40, "eta": now - 86400 * 39},
    ]}))
    manifest, report = manifest_file.fetch(Window(now - 3600, now), path)
    assert report.records == 1
    assert manifest.match(mmsi=636020115, at=now).transit.vessel_name == "MV KATERYNA"
    assert manifest.match(mmsi=111111111, at=now) is None


def test_manifest_absent_refuses_rather_than_deriving_one_from_ais():
    """Build plan Section 0: the cooperative source cannot be AIS."""

    with pytest.raises(SourceUnavailable, match="never reconstructed from AIS"):
        manifest_file.fetch(Window(0, 1))


def test_manifest_accepts_iso_timestamps(tmp_path):
    path = tmp_path / "m.json"
    path.write_text(json.dumps([{
        "vessel_name": "MV ISO", "origin_port": "Odesa", "dest_port": "Constanta",
        "etd": "2026-08-29T00:00:00Z", "eta": "2026-08-29T12:00:00Z"}]))
    manifest, report = manifest_file.fetch(Window(1787961600, 1787990400), path)
    assert report.records == 1


# --------------------------------------------------------------------------
# GFW derived events
# --------------------------------------------------------------------------

def test_gfw_normalises_an_encounter_with_its_counterpart():
    ev = gfw._normalise(
        {"id": "abc123", "start": "2026-06-01T10:00:00Z", "end": "2026-06-01T14:30:00Z",
         "position": {"lat": 46.31, "lon": 31.30},
         "vessel": {"ssvid": "352001999", "name": "MT KAPITAN VORONIN"},
         "encounter": {"vessel": {"ssvid": "352001777", "name": "MT NEPTUN TRADER"}}},
        "encounter",
    )
    assert ev.mmsi == 352001999 and ev.counterpart_mmsi == 352001777
    assert ev.duration_s == 4.5 * 3600
    assert "MT NEPTUN TRADER" in ev.note()


def test_gfw_needs_a_token():
    with pytest.raises(SourceUnavailable, match="GFW_API_TOKEN"):
        gfw.fetch(Window(0, 1000))


# --------------------------------------------------------------------------
# night, from the window's own timestamp
# --------------------------------------------------------------------------

def test_solar_elevation_separates_black_sea_day_from_night():
    # 2026-06-21, Odesa: local noon vs local midnight
    noon = 1782043200.0      # 10:00 UTC == 13:00 local
    assert _solar_elevation_deg(46.5, 30.7, noon) > 50.0
    assert _solar_elevation_deg(46.5, 30.7, noon - 12 * 3600) < -6.0
    assert not _is_night((40.85, 27.35, 47.45, 41.95), noon)
    assert _is_night((40.85, 27.35, 47.45, 41.95), noon - 12 * 3600)


# --------------------------------------------------------------------------
# the real-scene builder
# --------------------------------------------------------------------------

def _refuse_everything(monkeypatch):
    """Make every connector unavailable, so no test touches the network."""

    from maritime_sa.sources import adsb, gpsjam

    def refuse(name):
        def _f(*a, **k):
            raise SourceUnavailable(name, "disabled in tests")
        return _f

    for mod, name in ((adsb, "adsb.lol"), (gpsjam, "gpsjam"), (openmeteo, "open-meteo")):
        monkeypatch.setattr(mod, "fetch", refuse(name))


def test_real_scene_degrades_every_layer_without_failing(monkeypatch):
    """No keys, no network: an empty scene that says why, not a crash."""

    _refuse_everything(monkeypatch)
    bundle = build_archive_scene(time.time() - 86400 * 5)

    assert bundle.provenance is not None
    assert not bundle.is_synthetic
    assert bundle.scene.contacts == []
    for layer in ("ais", "interference", "environment", "manifest", "derived_events", "eo"):
        assert layer in bundle.provenance.degraded_layers, layer
    # the geometry layers are published reference data and always present
    assert bundle.scene.geofences.corridors[0].corridor_id == "ODESA-SW-01"
    assert "CAM-PIVDENNYI-E" in bundle.scene.cameras
    assert bundle.scene.ports


def test_eo_is_always_declared_unavailable_in_a_real_scene(monkeypatch):
    _refuse_everything(monkeypatch)
    bundle = build_archive_scene(time.time() - 86400 * 5)
    eo = bundle.provenance.by_layer("eo")[0]
    assert not eo.ok and "no public feed" in eo.detail


def test_archived_ais_replays_all_the_way_through_the_pipeline(monkeypatch):
    """Record a feed, replay the window, and score it end to end."""

    _refuse_everything(monkeypatch)
    syn = build_watch_scene()
    shift = (time.time() - 86400 * 4) - syn.scene.now
    moved = AisFeed(
        positions=[dataclasses.replace(p, t=p.t + shift) for p in syn.feed.positions],
        statics=[dataclasses.replace(s, t=s.t + shift) for s in syn.feed.statics],
    )
    ais_store.record(moved, source="test")

    t1 = syn.scene.now + shift
    bundle = build_real_scene(Window(t1 - 6 * 3600, t1))

    assert bundle.provenance.layer_ok("ais")
    assert len(bundle.scene.tracks) > 20
    assert len(bundle.scene.contacts) == len(bundle.scene.tracks)

    result = run_watch(bundle.scene, bundle.feed)
    queued = {q.contact_id for q in result.prioritisation.queue}
    # the planted spoofer is still found from replayed, re-ingested data
    assert f"AIS-{syn.spoofer_mmsi}" in queued


def test_ais_derived_interference_terms_are_measured_from_the_feed(monkeypatch):
    """The AIS self-report and behavioural halves of I(x, t) come off the feed."""

    _refuse_everything(monkeypatch)
    t0 = time.time() - 86400 * 6
    # every report confesses dead-reckoning, from one cell
    ais_store.record(_sample_feed(t0, n=30))
    bundle = build_real_scene(Window(t0 - 60, t0 + 4 * 3600))

    derived = [r for r in bundle.provenance.reports if r.source == "ais_derived"]
    assert derived and derived[0].ok
    sample = bundle.scene.interference.sample(46.0, 30.9, t0 + 600)
    assert sample.contributions["ais_self"] == 1.0


def test_seeded_scenario_is_untouched_and_needs_no_network():
    """The offline demo and the retro labelled set must not have moved."""

    bundle = build_watch_scene()
    assert bundle.is_synthetic and bundle.provenance is None
    assert bundle.spoofer_mmsi == 271000999
    assert len(bundle.scene.contacts) == 30


# --------------------------------------------------------------------------
# live-API checks, opt-in
# --------------------------------------------------------------------------

@pytest.mark.network
def test_gpsjam_archive_returns_black_sea_cells():
    from maritime_sa.sources import gpsjam

    t1 = time.time() - 86400 * 2
    field, report = gpsjam.fetch(Window(t1 - 3600, t1))
    assert report.ok and report.mode == "archive"
    assert field.sample(44.6, 33.5, t1).contributions.get("adsb") is not None


@pytest.mark.network
def test_openmeteo_serves_both_live_and_archive():
    now = time.time()
    live, r_live = openmeteo.fetch(Window(now - 3600, now))
    old, r_old = openmeteo.fetch(Window(now - 86400 * 30 - 3600, now - 86400 * 30))
    assert r_live.mode == "live" and r_old.mode == "archive"
    assert 0.0 <= live.current.rate_kn < 10.0
    assert 0.0 <= old.wind.rate_kn < 100.0
