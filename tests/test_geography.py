"""Scenery must be afloat.

Every synthetic position is checked against a land mask. The demo's whole
claim is that an operator can trust what the console draws, and a merchant
steaming across Bessarabia costs that in the first five seconds -- before
anyone reads a ledger.

Two failure shapes, and the second is the one that actually bit:

* a *waypoint* on land, which is obvious once plotted;
* a *leg* between two waypoints that are each in water but whose straight
  line crosses a headland. The corridor centreline ran overland between the
  Dniester liman and the Danube delta this way, and every hull following it
  inherited the fault, on all thirty days.

So the check samples along each leg, not just at its ends. It is skipped
rather than failed when ``global-land-mask`` is absent, so the offline
install path stays intact; it is in the ``dev`` extra.
"""

import pytest

from maritime_sa import month, scenario

globe = pytest.importorskip(
    "global_land_mask", reason="global-land-mask not installed"
).globe


def _on_land(positions):
    return [
        (round(p.lat, 4), round(p.lon, 4), p.mmsi)
        for p in positions
        if globe.is_land(p.lat, p.lon)
    ]


def test_seeded_scene_is_afloat():
    bad = _on_land(scenario.build_watch_scene().feed.positions)
    assert not bad, f"{len(bad)} seeded positions on land, e.g. {bad[:5]}"


@pytest.mark.parametrize("day", [d for d in month.month_days()], ids=lambda d: d.vignette or f"quiet-{d.index}")
def test_demo_month_day_is_afloat(day):
    bad = _on_land(month.build_month_scene(at=day.end - 1).feed.positions)
    assert not bad, f"{len(bad)} positions on land, e.g. {bad[:5]}"


@pytest.mark.parametrize(
    "name,line",
    [
        ("corridor", scenario.CORRIDOR_CENTRELINE),
        ("constanta-bosphorus", scenario.CONSTANTA_BOSPHORUS_CENTRELINE),
        ("bosphorus-caucasus", scenario.BOSPHORUS_CAUCASUS_CENTRELINE),
        ("georgia-bosphorus", scenario.GEORGIA_BOSPHORUS_CENTRELINE),
    ],
)
def test_lane_legs_do_not_cross_land(name, line):
    """The leg check, run on the declared geometry rather than on a sampling
    of hulls that happened to be underway when a scene was built."""

    for a, b in zip(line, line[1:]):
        for i in range(101):
            f = i / 100
            lat = a.lat + (b.lat - a.lat) * f
            lon = a.lon + (b.lon - a.lon) * f
            assert not globe.is_land(lat, lon), (
                f"{name}: leg ({a.lat},{a.lon})->({b.lat},{b.lon}) crosses land "
                f"at ({lat:.3f},{lon:.3f})"
            )
