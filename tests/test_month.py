"""The 30-day demo month: its plan, and the four kinds of day it contains.

The full harness (`maritime-sa retro --month`) builds and scores all thirty
days, which is too slow for every test run. What is pinned here is one day of
each kind -- an alerting scenario, an exculpatory one, a classified silence,
and a day with nothing planted -- plus the invariants of the schedule itself,
because "one vignette per day, fourteen days, no repeats" is the claim the
whole demo rests on.
"""

import pytest

from maritime_sa.month import (
    MONTH_DAYS,
    VIGNETTES,
    build_month_scene,
    day_for,
    month_days,
    month_schedule,
)
from maritime_sa.pipeline import evidence_card, run_watch


def _day(vid: str):
    return next(d for d in month_days() if d.vignette == vid)


def _run(vid: str):
    day = _day(vid)
    bundle = build_month_scene(day.start + 3600.0)
    return bundle, run_watch(bundle.scene, bundle.feed)


# --- the plan --------------------------------------------------------------

def test_schedule_places_each_vignette_on_its_own_day():
    sched = month_schedule()
    assert len(sched) == len(VIGNETTES)
    assert len(set(sched.values())) == len(VIGNETTES), "a vignette repeats"
    assert len(set(sched)) == len(VIGNETTES), "two vignettes share a day"
    assert all(0 <= i < MONTH_DAYS for i in sched)


def test_sixteen_days_carry_nothing():
    quiet = [d for d in month_days() if d.vignette is None]
    assert len(quiet) == MONTH_DAYS - len(VIGNETTES) == 16


def test_the_schedule_is_seeded_not_random():
    assert month_schedule() == month_schedule()
    assert month_schedule(seed=7) != month_schedule(seed=8)


def test_an_instant_resolves_to_the_day_containing_it():
    d = month_days()[5]
    assert day_for(d.start + 12 * 3600).index == d.index
    assert day_for(d.start).index == d.index
    assert day_for(d.end).index == d.index + 1


# --- a day with nothing on it ----------------------------------------------

def test_a_quiet_day_raises_nothing():
    quiet = next(d for d in month_days() if d.vignette is None)
    bundle = build_month_scene(quiet.start + 3600.0)
    result = run_watch(bundle.scene, bundle.feed)
    assert result.prioritisation.queue == [], (
        "background traffic must not raise alerts; the sixteen quiet days are "
        "the denominator the false-alarm rate is measured against"
    )
    assert bundle.scene.contacts, "a quiet day is still a populated picture"


# --- one day of each other kind --------------------------------------------

def test_the_fast_contact_day_leads_the_queue():
    _bundle, result = _run("fast-contact")
    top = result.prioritisation.queue[0]
    assert top.contact_id == "EO-FAST-01"
    assert top.recommended_action.value == "request_air_defence"
    assert top.time_critical


def test_the_jamming_day_exculpates_instead_of_alerting():
    bundle, result = _run("ambient-jamming")
    pr = result.prioritisation
    assert pr.queue == [], "a jammed neighbourhood is not fourteen threats"
    assert len(pr.monitoring) >= 14, "the exculpated hulls must still be visible"

    # and the exculpation has to be readable, not merely computed
    card = evidence_card(result, "AIS-273345001")
    assert "posterior" in card
    assert "CONSIDERED AND REJECTED" in card
    assert "isolated spoofer" in card


@pytest.mark.parametrize(
    "vid,contact_id,expected",
    [
        ("defensive-silence", "AIS-215881000", "defensive_silence"),
        ("receiver-coverage", "AIS-273990777", "receiver_coverage"),
        ("slot-collision", "AIS-341880001", "slot_collision"),
        ("gap-reappear", "AIS-352004111", "unexplained"),
    ],
)
def test_each_silence_is_attributed_to_its_own_cause(vid, contact_id, expected):
    bundle, _result = _run(vid)
    contact = bundle.scene.contact(contact_id)
    assert contact is not None and contact.track is not None
    gaps = contact.track.gaps
    assert gaps, f"{vid} is supposed to contain a silence"
    worst = max(gaps, key=lambda g: g.end_t - g.start_t)
    assert worst.classification.value == expected


def test_only_the_jamming_day_has_a_denial_region():
    """Interference is an event, not permanent scenery."""

    jam, _ = _run("ambient-jamming")
    quiet_day = next(d for d in month_days() if d.vignette is None)
    quiet = build_month_scene(quiet_day.start + 3600.0)
    here = (45.95, 30.85)
    assert jam.scene.interference.sample(*here, jam.scene.now).present
    assert not quiet.scene.interference.sample(*here, quiet.scene.now).present
