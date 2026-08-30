"""Live-capture CSV recorder (§2.5.1). The point of the NOAA-compatible schema is
that a live capture round-trips into a replayable golden window, so that is what
is tested here — no network involved."""
from datetime import datetime, timezone

import pytest

from trustline.adapters import ais_csv_recorder as rec
from trustline.replay.golden import load_vessel_inputs


def _pos(mmsi, t, lat, lon, sog=9.0, cog=88.0):
    return {"MessageType": "PositionReport",
            "MetaData": {"MMSI": mmsi, "ShipName": "META NAME", "time_utc": t},
            "Message": {"PositionReport": {
                "UserID": mmsi, "Latitude": lat, "Longitude": lon,
                "Sog": sog, "Cog": cog, "TrueHeading": int(cog), "NavigationalStatus": 0}}}


def _static(mmsi):
    return {"MessageType": "ShipStaticData",
            "MetaData": {"MMSI": mmsi},
            "Message": {"ShipStaticData": {
                "UserID": mmsi, "Name": "STATIC NAME ", "ImoNumber": 9074729,
                "CallSign": "ABCD", "Type": 70,
                "Dimension": {"A": 120, "B": 60, "C": 15, "D": 15}}}}


def test_writes_noaa_compatible_header(tmp_path):
    r = rec.CsvRecorder(tmp_path)
    r.write_position(_pos(273123456, "2026-07-19T20:00:00Z", 46.1, 31.0))
    r.close()
    f = next(tmp_path.glob("ais_*.csv"))
    assert f.read_text().splitlines()[0].split(",") == rec.COLUMNS


def test_static_enriches_later_positions(tmp_path):
    r = rec.CsvRecorder(tmp_path)
    r.note_static(_static(273123456))
    r.write_position(_pos(273123456, "2026-07-19T20:00:00Z", 46.1, 31.0))
    r.close()
    row = next(tmp_path.glob("ais_*.csv")).read_text().splitlines()[1].split(",")
    d = dict(zip(rec.COLUMNS, row))
    assert d["VesselName"] == "STATIC NAME"      # trimmed, beats the MetaData name
    assert d["VesselType"] == "70"
    assert d["Length"] == "180"                  # A+B
    assert d["Width"] == "30"                    # C+D


def test_ais_sentinel_positions_are_dropped(tmp_path):
    r = rec.CsvRecorder(tmp_path)
    r.write_position(_pos(1, "2026-07-19T20:00:00Z", 91.0, 181.0))   # "unavailable"
    r.write_position(_pos(2, "2026-07-19T20:00:00Z", 46.0, 31.0))
    r.close()
    assert r.rows == 1


def test_capture_round_trips_into_a_replayable_window(tmp_path, monkeypatch):
    gdir = tmp_path / "golden"
    gdir.mkdir()
    monkeypatch.setattr("trustline.adapters.marine_cadastre.golden_dir", lambda: gdir)

    r = rec.CsvRecorder(tmp_path)
    r.note_static(_static(273123456))
    for i in range(12):
        r.write_position(_pos(273123456, f"2026-07-19T20:{i:02d}:00Z", 46.0 + i * 0.001, 31.0))
        r.write_position(_pos(273999999, f"2026-07-19T20:{i:02d}:00Z", 46.5 + i * 0.001, 31.2))
    r.close()

    out = rec.slice_to_golden(
        list(tmp_path.glob("ais_*.csv")), (45.9, 30.9, 46.2, 31.1),
        datetime(2026, 7, 19, 19, tzinfo=timezone.utc),
        datetime(2026, 7, 19, 21, tzinfo=timezone.utc), window_id="live-test")

    vessels, t0, t1 = load_vessel_inputs(out)
    # the second vessel sits outside the bbox and must be filtered out
    assert [v.mmsi for v in vessels] == [273123456]
    assert len(vessels[0].messages) == 12
    assert vessels[0].static.ship_type == 70
    assert t0 < t1


def test_status_is_serialisable(tmp_path):
    import json
    r = rec.CsvRecorder(tmp_path)
    r.write_position(_pos(273123456, "2026-07-19T20:00:00Z", 46.1, 31.0))
    r.flush()
    s = json.loads((tmp_path / "_status.json").read_text())
    assert s["rows"] == 1 and s["schema"] == "noaa_marine_cadastre_compatible"
    r.close()
