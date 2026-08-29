"""NGA broadcast-warning parsing -> geofence zones.

Everything here runs offline against recorded upstream shapes. The live pull is
covered by the ``network`` mark in test_sources.py style; what matters for
correctness is the text -> geometry step, because a warning that fails to parse
silently becomes a hazard the operator is never shown.
"""

from __future__ import annotations

import time

import pytest

from maritime_sa.geofence import ZoneKind
from maritime_sa.sources import navtex
from maritime_sa.sources.base import SourceUnavailable, Window


def _win() -> Window:
    return Window(time.time() - 3600, time.time())


def _payload(*warnings):
    return {"broadcast-warn": list(warnings)}


def _warn(text, num=1, year=2026, area="A", sub="55"):
    return {"navArea": area, "msgNumber": num, "msgYear": year,
            "subregion": sub, "issueDate": "2026-01-01", "text": text}


# real shapes, trimmed, from msi.nga.mil
MINING = ("BLACK SEA. UKRAINE. DNC 10. MINING OPERATIONS IN PROGRESS UNTIL "
          "FURTHER NOTICE IN AREAS BOUND BY: A. 46-22.50N 030-45.10E, "
          "46-20.20N 030-53.10E, 46-11.90N 030-47.10E, 46-14.10N 030-40.00E. "
          "B. 46-04.40N 030-28.40E, 46-04.50N 030-31.10E, 45-58.00N 030-28.00E, "
          "45-48.10N 030-18.30E.")
DRIFTING = ("BLACK SEA. ROMANIA. DNC 10. MINES REPORTED IN AREA WITHIN FIVE "
            "MILES OF 45-07.10N 030-09.70E.")
BALTIC = ("BALTIC SEA. MINES REPORTED IN AREA BOUND BY 55-10.00N 018-20.00E, "
          "55-20.00N 018-40.00E, 55-00.00N 018-50.00E.")


def _fetch(monkeypatch, payload):
    monkeypatch.setattr(navtex, "http_get", lambda *a, **k: payload)
    return navtex.fetch(_win())


def test_lettered_subareas_become_separate_zones(monkeypatch):
    res, rep = _fetch(monkeypatch, _payload(_warn(MINING, num=2452, year=2023)))
    assert [z.zone_id for z in res.zones] == ["NGA-2452-2023-A", "NGA-2452-2023-B"]
    # merging them would draw one hull spanning the gap between the two boxes
    assert len(res.zones[0].polygon) == 4
    assert len(res.zones[1].polygon) == 4
    assert rep.ok


def test_hazard_class_comes_from_the_whole_warning_not_the_sub_area(monkeypatch):
    """"MINING OPERATIONS" sits in the preamble, before "A."."""
    res, _ = _fetch(monkeypatch, _payload(_warn(MINING, num=2452, year=2023)))
    assert {z.kind for z in res.zones} == {ZoneKind.MINE_DANGER}


def test_degrees_decimal_minutes_are_converted(monkeypatch):
    res, _ = _fetch(monkeypatch, _payload(_warn(MINING, num=2452, year=2023)))
    first = res.zones[0].polygon[0]
    assert first.lat == pytest.approx(46 + 22.50 / 60, abs=1e-6)
    assert first.lon == pytest.approx(30 + 45.10 / 60, abs=1e-6)


def test_single_point_with_worded_radius_becomes_a_circle(monkeypatch):
    res, _ = _fetch(monkeypatch, _payload(_warn(DRIFTING, num=2017, year=2023)))
    assert len(res.zones) == 1
    z = res.zones[0]
    assert z.kind is ZoneKind.MINE_DANGER
    assert len(z.polygon) > 8                     # circle_polygon, not a line
    lats = [p.lat for p in z.polygon]
    assert min(lats) < 45 + 7.10 / 60 < max(lats)  # centred on the reported point


def test_warnings_outside_the_aoi_are_dropped(monkeypatch):
    res, _ = _fetch(monkeypatch, _payload(_warn(BALTIC, num=99)))
    assert res.zones == []
    assert res.in_aoi == 0


def test_black_sea_warnings_arrive_as_hydrolant_not_navarea_iii(monkeypatch):
    """The trap: filtering the upstream feed on navArea=III returns nothing.

    Black Sea items are relayed under navArea "A". If this ever regresses to a
    navArea filter the layer would report "no warnings" rather than "wrong
    query" -- absence of evidence read as absence of hazard.
    """
    res, _ = _fetch(monkeypatch, _payload(_warn(MINING, num=1, area="A", sub="55")))
    assert res.zones, "a navArea 'A' Black Sea warning must still be picked up"


def test_unparseable_warning_still_surfaces_as_text(monkeypatch):
    """Corridor instructions are prose; no geometry, but they still apply."""
    prose = "BLACK SEA. UKRAINE. COASTAL APPROACH INSTRUCTIONS 0200Z TO 1700Z DAILY."
    res, _ = _fetch(monkeypatch, _payload(_warn(prose, num=682)))
    assert res.zones == []
    assert len(res.warnings) == 1
    assert "COASTAL APPROACH" in res.warnings[0]["text"]


def test_empty_feed_degrades_rather_than_returning_a_clean_picture(monkeypatch):
    with pytest.raises(SourceUnavailable):
        _fetch(monkeypatch, _payload())


@pytest.mark.network
def test_live_feed_parses(monkeypatch):
    res, rep = navtex.fetch(_win())
    assert rep.ok and res.considered > 0


def test_mine_danger_broadcasts_still_count_as_warnings_in_force():
    """A mining-operations broadcast is a NAVTEX warning in force.

    It is classified MINE_DANGER so it draws as a hazard, but the forensic
    package must still list it -- it establishes what the master was told.
    Hand-placed zones, which carry no broadcast text, must stay out.
    """
    from maritime_sa.geodesy import LatLon
    from maritime_sa.geofence import GeofenceSet, Zone, circle_polygon

    gf = GeofenceSet()
    gf.zones.extend([
        Zone("BROADCAST-MINE", ZoneKind.MINE_DANGER,
             tuple(circle_polygon(LatLon(46.0, 30.5), 5.0)),
             text="MINING OPERATIONS IN PROGRESS", source="NGA"),
        Zone("HAND-ANCHORAGE", ZoneKind.ANCHORAGE,
             tuple(circle_polygon(LatLon(46.5, 31.0), 3.0)), source="USPA"),
    ])
    ids = {z.zone_id for z in gf.navtex_in_force(1_800_000_000.0)}
    assert ids == {"BROADCAST-MINE"}
