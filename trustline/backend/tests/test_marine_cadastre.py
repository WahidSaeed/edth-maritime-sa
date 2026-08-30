"""NOAA Marine Cadastre adapter — parse a synthetic day-zip into a golden window."""
import io
import json
import zipfile
from datetime import datetime, timezone

import pytest

from trustline.adapters import marine_cadastre as mc
from trustline.replay.golden import load_vessel_inputs


_CSV = "MMSI,BaseDateTime,LAT,LON,SOG,COG,Heading,VesselName,IMO,CallSign,VesselType,Status,Length,Width\n"


def _row(mmsi, t, lat, lon, sog=10.0, cog=90.0, vt=70):
    return f"{mmsi},{t},{lat},{lon},{sog},{cog},{int(cog)},TEST {mmsi},9074729,ABCD,{vt},0,180,28\n"


@pytest.fixture
def fake_zip(tmp_path):
    rows = _CSV
    for i in range(20):
        for mmsi in (367000001, 367000002):
            t = f"2023-12-15T14:{i:02d}:00"
            rows += _row(mmsi, t, 40.5 + i * 0.001, -74.0 - i * 0.001)
    p = tmp_path / "AIS_2023_12_15.zip"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("AIS_2023_12_15.csv", rows)
    return p


def test_extract_window_writes_replayable_golden(fake_zip, tmp_path, monkeypatch):
    gdir = tmp_path / "golden"
    gdir.mkdir()
    monkeypatch.setattr(mc, "golden_dir", lambda: gdir)
    start = datetime(2023, 12, 15, 14, 0, tzinfo=timezone.utc)
    out = mc.extract_window(fake_zip, (40.3, -74.3, 40.8, -73.6),
                            start, datetime(2023, 12, 15, 15, 0, tzinfo=timezone.utc),
                            window_id="noaa-test")
    assert out.exists()
    meta = json.loads(out.with_suffix(".meta.json").read_text())
    assert meta["source"] == "NOAA Marine Cadastre" and meta["provenance"] == "calibration"
    assert meta["n_vessels"] == 2

    vessels, t0, t1 = load_vessel_inputs(out)
    assert len(vessels) == 2
    assert all(len(v.messages) == 20 for v in vessels)
    assert vessels[0].static.ship_type == 70


def test_offline_download_refuses_without_cache(monkeypatch):
    monkeypatch.setenv("NETWORK_MODE", "offline")
    with pytest.raises(FileNotFoundError):
        mc.download_day("1999-01-01")
