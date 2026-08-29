from datetime import datetime, timezone

from trustline.ingest.normalize import normalize, static_from


def test_aisstream_position_report():
    raw = {"MessageType": "PositionReport",
           "MetaData": {"MMSI": 273123456, "time_utc": "2026-07-19T20:00:00Z"},
           "Message": {"PositionReport": {"MessageID": 1, "UserID": 273123456, "Latitude": 46.1,
                                          "Longitude": 31.0, "Sog": 12.4, "Cog": 90.1,
                                          "TrueHeading": 91, "NavigationalStatus": 0,
                                          "PositionAccuracy": True}}}
    m = normalize(raw)
    assert m.mmsi == 273123456 and m.has_position and m.sog_kn == 12.4
    assert m.received_at == datetime(2026, 7, 19, 20, 0, tzinfo=timezone.utc)


def test_sentinels_become_none():
    raw = {"MetaData": {"MMSI": 1}, "Message": {"PositionReport": {"MessageID": 1, "UserID": 1,
           "Latitude": 91.0, "Longitude": 181.0, "Sog": 102.3, "Cog": 360.0, "TrueHeading": 511}}}
    m = normalize(raw)
    assert m.lat is None and m.lon is None and m.sog_kn is None and m.cog_deg is None


def test_marine_cadastre_inline_static():
    raw = {"MetaData": {"MMSI": 273123456}, "Message": {"PositionReport": {"Latitude": 40.5, "Longitude": -74.0}},
           "_static": {"imo": 9074729, "name": "X", "ship_type": 70, "length": 200, "width": 30}}
    s = static_from(raw)
    assert s.imo == 9074729 and s.ship_type == 70 and s.dim_bow == 200
