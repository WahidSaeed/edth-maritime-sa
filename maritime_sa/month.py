"""A 30-day synthetic demo month: one vignette per event day, offline.

The seeded scene in :mod:`maritime_sa.scenario` is a single six-hour window
carrying every planted case at once. That is the right shape for the retro
harness -- one instant, one labelled set -- and the wrong shape for showing
somebody what the system does, because fourteen simultaneous alerts read as
noise.

This module spreads the same kind of material over a month. Thirty UTC days
ending at :data:`MONTH_END`; a seeded draw puts **one** vignette on each of
fourteen distinct days and leaves the other sixteen quiet. No day carries two,
no vignette repeats, and the quiet days are load-bearing: they are the
false-alarm denominator, and "the system stayed silent" is the hardest claim
to demonstrate without them.

Each day is its own window, built and scored at that day's end. That is what
lets the console show a *verdict* per day rather than one verdict smeared
across a month -- the pipeline runs per day, so scrubbing to day 9 gives day
9's real ledger rather than a cached headline. A vignette starts at its own
hour inside the day (which is what the playhead reveals as it moves) and its
evidential condition persists to the day's end, because the detectors read
``scene.now``.

Everything here is synthetic and says so: :attr:`ScenarioBundle.provenance`
stays ``None``, which is what marks a scene as simulated everywhere else in
the system. No key, no network, no replay store -- the whole month is a pure
function of ``seed``.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from .ais import AisFeed, AisPositionReport, AisStaticReport
from .contacts import Contact, ContactKind, ProtectedAsset
from .environment import DriftVector, EnvironmentField
from .eo import EoDetection, EoTrack
from .geodesy import LatLon, destination, haversine_m, initial_bearing_deg, m_to_nm, nm_to_m
from .manifest import Manifest
from .scene import Scene
from .scenario import (
    BASIN_PORTS,
    BOSPHORUS_CAUCASUS_CENTRELINE,
    CONSTANTA_BOSPHORUS_CENTRELINE,
    CORRIDOR_CENTRELINE,
    GEORGIA_BOSPHORUS_CENTRELINE,
    NOW,
    OCCUPIED_PORTS,
    SHIP_TYPE_CARGO,
    SHIP_TYPE_FISHING,
    SHIP_TYPE_PASSENGER,
    SHIP_TYPE_TANKER,
    ScenarioBundle,
    _cameras,
    _frozen_spoof_fixes,
    _geofences,
    _interference_field,
    _is_night,
    _manifest,
    _route_fixes,
    _ship_type_for,
    valid_imo,
)
from .tracks import TrackEngine

# AIS type codes the seeded scene never needed. Between them and the four it
# already had, the month puts all ten drawn hull classes on the map.
SHIP_TYPE_TUG = 52
SHIP_TYPE_PILOT = 50
SHIP_TYPE_MILITARY = 35
SHIP_TYPE_SURVEY = 34          # "diving ops" -- the cable/survey hull
SHIP_TYPE_SAILING = 36
SHIP_TYPE_HIGH_SPEED = 40
SHIP_TYPE_OTHER = 90

DAY_S = 86400.0
MONTH_DAYS = 30
# Anchored to a UTC midnight so a "day" is a real calendar day rather than an
# arbitrary six-hour offset from the seeded scene's epoch.
MONTH_END = float(math.floor(NOW / DAY_S) * DAY_S)
MONTH_START = MONTH_END - MONTH_DAYS * DAY_S

# The background cadence. 15 min is the gap threshold (tracks.py), so 2 min
# leaves plenty of headroom while keeping a 24 h day to ~720 fixes a hull.
BACKGROUND_DT_S = 120.0
# Vignette hulls report faster: some of the identity tests want the detail.
VIGNETTE_DT_S = 60.0


# --------------------------------------------------------------------------
# the fourteen
# --------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Vignette:
    vid: str
    title: str
    blurb: str
    expect: str                 # the headline the console shows on that day
    exculpatory: bool = False   # true => the demo point is that nothing fires
    # --- what the retro harness scores this day against ----------------
    contact_id: str = ""        # the hull the case is about
    threat: bool = False        # ground truth, for calibration
    expect_rank: int | None = None      # required queue rank, None => stay quiet
    expect_gap: str | None = None       # required GapClass on the case hull
    # Every hull belonging to this event. Usually just the one; the spoofed
    # ring is five, and counting the other four as false positives would
    # understate precision for no reason other than bookkeeping.
    case_group: tuple[str, ...] = ()

    @property
    def hulls(self) -> tuple[str, ...]:
        return self.case_group or ((self.contact_id,) if self.contact_id else ())


VIGNETTES: tuple[Vignette, ...] = (
    Vignette("fast-contact", "Fast contact closing on an anchored merchant",
             "Night, low freeboard, 34 kn, no AIS, EO-only, tracking onto a laden hull at anchor.",
             "request_air_defence",
             contact_id="EO-FAST-01", threat=True, expect_rank=1),
    Vignette("drifting-mine", "Unpowered drifter on the current",
             "Velocity matches current+wind, no wake, tiny cross-section, no transponder.",
             "hazard_broadcast",
             contact_id="EO-DRIFT-01", threat=False, expect_rank=1),
    Vignette("sts-transfer", "Ship-to-ship transfer outside the anchorage",
             "Two tankers paired at walking pace 9 nm outside the designated anchorage.",
             "generate_dossier",
             contact_id="AIS-352001999", threat=True, expect_rank=1),
    Vignette("gap-reappear", "Silence, then a reappearance 30 nm off",
             "A long unexplained gap with no coverage, density or manifest explanation.",
             "generate_dossier",
             contact_id="AIS-352004111", threat=True, expect_rank=1, expect_gap="unexplained"),
    Vignette("identity-theft", "A second hull broadcasting a declared identity",
             "A stolen MMSI/IMO/name transmitted 90 nm from the real ship, from a clean cell.",
             "generate_dossier",
             contact_id="AIS-271000999", threat=True, expect_rank=1),
    Vignette("neighbourhood-spoof", "Small craft snapped onto a spoofed ring",
             "Five hulls frozen on an exact circle with clean accuracy flags -- spoofing, not jamming.",
             "generate_dossier",
             contact_id="AIS-272500401", threat=True, expect_rank=5,
             case_group=tuple(f"AIS-{272500401 + i}" for i in range(5))),
    Vignette("ambient-jamming", "Fourteen hulls degrade together",
             "A whole neighbourhood loses GNSS at once: jamming, and therefore exculpatory.",
             "none", exculpatory=True,
             contact_id="AIS-273345001", threat=False, expect_rank=None),
    Vignette("defensive-silence", "A manifested ship goes dark in the corridor",
             "Expected behaviour in this corridor, classified as such and not flagged.",
             "none", exculpatory=True,
             contact_id="AIS-215881000", threat=False, expect_rank=None, expect_gap="defensive_silence"),
    Vignette("receiver-coverage", "Silence where the receivers do not reach",
             "A gap in the thin south-west coverage: attributed to the shore station, not the hull.",
             "none", exculpatory=True,
             contact_id="AIS-273990777", threat=False, expect_rank=None, expect_gap="receiver_coverage"),
    Vignette("slot-collision", "Silence in a crowded anchorage",
             "Twenty-eight hulls in VHF range; slot exhaustion explains the missing reports.",
             "none", exculpatory=True,
             contact_id="AIS-341880001", threat=False, expect_rank=None, expect_gap="slot_collision"),
    Vignette("weather-deviation", "Off the corridor, down-set",
             "A manifested hull outside her buffer with the set and drift recorded beside it.",
             "warn_master",
             contact_id="AIS-341210006", threat=False, expect_rank=1),
    Vignette("cable-loiter", "Loitering over the cable route",
             "A survey hull working a box beside the Boyko Towers exclusion zone for hours.",
             "task_patrol",
             contact_id="AIS-273991234", threat=True, expect_rank=1),
    Vignette("zone-approach", "Standing into a mine danger area",
             "A laden merchant off-corridor and heading into a declared mine danger area.",
             "reroute_in_corridor",
             contact_id="AIS-636020117", threat=True, expect_rank=1),
    Vignette("frozen-motion", "Reporting way on from a position that never moves",
             "8 kn reported for hours from a fix that has not moved a metre. Isolated, no interference.",
             "generate_dossier",
             contact_id="AIS-272700808", threat=True, expect_rank=1),
)

VIGNETTE_BY_ID = {v.vid: v for v in VIGNETTES}


def month_schedule(seed: int = 7) -> dict[int, str]:
    """Day index (0..29) -> vignette id, for the fourteen event days.

    A seeded draw: fourteen distinct days out of thirty, each carrying exactly
    one vignette, sixteen days carrying none.
    """

    rng = random.Random(seed * 7919 + 11)
    days = sorted(rng.sample(range(MONTH_DAYS), len(VIGNETTES)))
    order = [v.vid for v in VIGNETTES]
    rng.shuffle(order)
    return dict(zip(days, order))


@dataclass(frozen=True, slots=True)
class Day:
    index: int
    start: float
    end: float                  # the instant the day's window is scored at
    vignette: str | None

    @property
    def date(self) -> str:
        return datetime.fromtimestamp(self.start, timezone.utc).strftime("%Y-%m-%d")


def day_for(at: float | None = None, *, seed: int = 7) -> Day:
    """The demo day containing ``at`` (clamped into the month)."""

    sched = month_schedule(seed)
    t = MONTH_END if at is None else float(at)
    t = min(max(t, MONTH_START), MONTH_END - 1.0)
    idx = int((t - MONTH_START) // DAY_S)
    idx = min(max(idx, 0), MONTH_DAYS - 1)
    start = MONTH_START + idx * DAY_S
    return Day(index=idx, start=start, end=start + DAY_S, vignette=sched.get(idx))


def month_days(seed: int = 7) -> list[Day]:
    sched = month_schedule(seed)
    return [
        Day(index=i, start=MONTH_START + i * DAY_S, end=MONTH_START + (i + 1) * DAY_S,
            vignette=sched.get(i))
        for i in range(MONTH_DAYS)
    ]


# --------------------------------------------------------------------------
# day assembly
# --------------------------------------------------------------------------

def _passage(waypoints, speed_kn: float, span_s: float) -> list[LatLon]:
    """Trim or keep a one-way route; never double it back on itself.

    A hull that steams out and returns ends the day within a few cables of
    where it started, and the frozen-position test compares first fix to last
    over the contiguous run: a round trip reads as "reports 12 kn, has moved
    0 m". That check is right -- it is what catches a spoofer -- so the
    scenery has to be honest instead, and background traffic makes real
    one-way passages along its own declared lane. Two consequences, both
    deliberate: a hull never wanders far enough off its corridor to raise a
    deviation on a quiet day, and one that runs out of lane simply stops
    reporting, which is what arriving in port looks like on AIS. Staggered
    starts keep somebody underway at every hour.
    """

    del speed_kn, span_s     # kept for symmetry with _circuit
    return list(waypoints)


def _circuit(waypoints, speed_kn: float, span_s: float) -> list[LatLon]:
    """Repeat a short pattern back and forth until it fills the span.

    Safe only where the frozen-position test cannot bite: a hull swinging at
    anchor reports well under ``UNDERWAY_MIN_SOG_KN`` so the test is skipped
    outright, and the survey box below is entered from a 35 nm transit, so
    first-to-last displacement stays far above the 10% floor.
    """

    wps = list(waypoints)
    need_m = speed_kn * 0.514444 * span_s * 1.05
    out = list(wps)
    have = sum(haversine_m(a, b) for a, b in zip(wps, wps[1:]))
    flip = True
    while have < need_m and len(wps) >= 2:
        leg = list(reversed(wps))[1:] if flip else wps[1:]
        out += leg
        have += sum(haversine_m(a, b) for a, b in zip(out[-len(leg) - 1:], out[-len(leg):]))
        flip = not flip
    return out


# One-way basin passages long enough to steam all day. Chained from the lane
# geometry in scenario.py rather than invented: Odesa approaches -> Sulina ->
# Constanta -> Bosphorus is a real 330 nm run.
_ODESA_TO_BOSPHORUS = [
    LatLon(46.52, 31.00), LatLon(46.30, 30.85), LatLon(46.00, 30.60),
    LatLon(45.55, 30.05), LatLon(45.20, 29.95), LatLon(44.90, 29.90),
    LatLon(44.60, 29.30), LatLon(44.12, 28.72), LatLon(43.55, 28.95),
    LatLon(42.60, 29.05), LatLon(41.55, 29.10), LatLon(41.29, 29.14),
]
_BOSPHORUS_TO_ODESA = list(reversed(_ODESA_TO_BOSPHORUS))


def _day_manifest(day: Day) -> tuple[Manifest, list]:
    """The declared manifest, shifted so the same transits are open on this day."""

    _base, transits = _manifest()
    offset = day.end - NOW
    shifted = [replace(t, etd=t.etd + offset, eta=t.eta + offset) for t in transits]
    return Manifest(shifted), shifted


@dataclass(slots=True)
class _Build:
    day: Day
    rng: random.Random
    manifest: Manifest
    transits: list
    gf: object
    env: EnvironmentField
    cameras: dict
    positions: list = field(default_factory=list)
    statics: list = field(default_factory=list)
    extra_contacts: list = field(default_factory=list)
    assets: list = field(default_factory=list)
    notes: dict = field(default_factory=dict)
    observed_loa: dict = field(default_factory=dict)
    handles: dict = field(default_factory=dict)

    def hour(self, h: float) -> float:
        return self.day.start + h * 3600.0

    def note(self, contact_id: str, text: str) -> None:
        self.notes.setdefault(contact_id, []).append(text)


def _static(mmsi: int, t: float, name: str, ship_type: int, loa: float, beam: float,
            *, imo: int | None = None, dest: str | None = None) -> AisStaticReport:
    return AisStaticReport(
        mmsi=mmsi, t=t, imo=imo, name=name, ship_type=ship_type,
        to_bow_m=loa * 0.6, to_stern_m=loa * 0.4,
        to_port_m=beam / 2, to_starboard_m=beam / 2, destination=dest,
    )


# Corridor hulls, keyed by the MMSI on their declared transit.
_CORRIDOR_ROUTES = {
    636020115: [LatLon(46.4979, 31.0686), LatLon(46.3306, 30.8639), LatLon(45.9671, 30.5703), LatLon(45.5783, 30.0846), LatLon(45.2000, 29.9500)],
    215881000: [LatLon(46.2420, 30.8519), LatLon(45.9678, 30.5607), LatLon(45.6201, 30.1180), LatLon(45.2476, 29.9565)],
    271000445: [LatLon(45.2000, 29.9500), LatLon(45.5783, 30.0846), LatLon(45.9671, 30.5703), LatLon(46.3306, 30.8639), LatLon(46.4979, 31.0686)],
    636020117: [LatLon(46.5002, 31.0013), LatLon(46.2102, 30.7805), LatLon(45.8861, 30.4844), LatLon(45.5687, 30.1318)],
    248001222: [LatLon(45.2274, 29.9421), LatLon(45.6201, 30.1180), LatLon(45.9279, 30.5178), LatLon(46.4549, 30.9765)],
    341210006: [LatLon(46.3602, 30.9084), LatLon(46.1119, 30.7039), LatLon(45.8101, 30.3797), LatLon(45.4903, 30.0377)],
}

_BASIN_ROUTES = {
    237704000: list(CONSTANTA_BOSPHORUS_CENTRELINE),
    240925000: list(CONSTANTA_BOSPHORUS_CENTRELINE),
    209884000: list(reversed(CONSTANTA_BOSPHORUS_CENTRELINE)),
    636092110: list(BOSPHORUS_CAUCASUS_CENTRELINE),
    372440000: list(GEORGIA_BOSPHORUS_CENTRELINE),
    271045500: list(reversed(GEORGIA_BOSPHORUS_CENTRELINE)),
}


def _background(b: _Build, *, skip: set[int] = frozenset()) -> None:
    """The traffic that is there every day: manifested merchants, on route."""

    by_mmsi = {t.mmsi: t for t in b.transits}
    span = b.day.end - b.day.start
    for mmsi, route in list(_CORRIDOR_ROUTES.items()) + list(_BASIN_ROUTES.items()):
        if mmsi in skip:
            continue
        t_ = by_mmsi.get(mmsi)
        if t_ is None:
            continue
        rng = random.Random(hash((mmsi, b.day.index)) & 0xFFFF)
        speed = rng.uniform(10.5, 13.5)
        # Sail at a different hour each. Some hulls are half way down the
        # lane when the day opens, some are still steaming when it closes.
        b.positions += _route_fixes(
            mmsi, _passage(route, speed, span), speed,
            b.day.start + rng.uniform(-9.0, 13.0) * 3600, dt_s=BACKGROUND_DT_S,
            seed=mmsi % 997 + b.day.index, end_t=b.day.end,
        )
        b.statics.append(_static(
            mmsi, b.day.start, t_.vessel_name, _ship_type_for(t_),
            t_.declared_loa_m or 100.0, t_.declared_beam_m or 20.0,
            imo=t_.imo, dest=t_.dest_port,
        ))


def _harbour_traffic(b: _Build) -> None:
    """Small craft, every day: the classes a merchant-only picture never shows.

    Deliberately kept on straight transits clear of the anchorage and port
    approach polygons -- a working boat turning circles inside one of those
    would trip the loiter detector, and a demo whose scenery raises alerts
    teaches the operator to ignore the queue.
    """

    span = b.day.end - b.day.start
    craft = [
        (272100301, "TUG ILICHIVSK-3", SHIP_TYPE_TUG, 32.0, 10.0, 7.5,
         [LatLon(46.36, 31.18), LatLon(46.20, 30.95), LatLon(45.80, 31.40)]),
        (272100302, "PILOT ODESA-1", SHIP_TYPE_PILOT, 22.0, 6.0, 8.0,
         [LatLon(46.46, 30.88), LatLon(46.10, 31.10)]),
        (272100303, "UKR PATROL P-190", SHIP_TYPE_MILITARY, 58.0, 9.0, 14.0,
         [LatLon(46.10, 30.60), LatLon(45.60, 31.20)]),
        (272100304, "SY MERIDIAN", SHIP_TYPE_SAILING, 14.0, 4.0, 6.0,
         [LatLon(45.88, 30.45), LatLon(45.50, 30.90)]),
        # 18 kn, not the 30-odd a real HSC makes: two fixes more than 5 nm
        # apart inside 15 min are what _duplicate_mmsi_positions reads as two
        # transmitters wearing one MMSI, and scenery must not trip that.
        (237990501, "HSC POSEIDON EXPRESS", SHIP_TYPE_HIGH_SPEED, 45.0, 11.0, 18.0,
         [LatLon(44.14, 28.70), LatLon(43.60, 29.60), LatLon(43.20, 32.50)]),
        (271990601, "FV KARADENIZ 7", SHIP_TYPE_FISHING, 24.0, 7.0, 6.5,
         [LatLon(44.60, 30.10), LatLon(44.20, 30.80)]),
        (271990602, "DSV BOSPHORUS SUPPORT", SHIP_TYPE_OTHER, 68.0, 15.0, 9.0,
         [LatLon(43.60, 31.20), LatLon(43.30, 31.90)]),
    ]
    for mmsi, name, stype, loa, beam, speed, route in craft:
        rng = random.Random(hash((mmsi, b.day.index)) & 0xFFFF)
        b.positions += _route_fixes(
            mmsi, _passage(route, speed, span), speed,
            b.day.start + rng.uniform(-6.0, 15.0) * 3600, dt_s=BACKGROUND_DT_S,
            seed=mmsi % 991 + b.day.index, end_t=b.day.end,
        )
        b.statics.append(_static(mmsi, b.day.start, name, stype, loa, beam))


# --------------------------------------------------------------------------
# the vignettes -- one per event day
# --------------------------------------------------------------------------

def _vig_fast_contact(b: _Build) -> None:
    now = b.day.end
    cam = b.cameras["CAM-PIVDENNYI-E"]
    anchored = ProtectedAsset(
        asset_id="ANCHORED-KATERYNA", kind="anchored_merchant",
        pos=LatLon(46.585, 31.030), crew=21, laden=True, name="MV KATERYNA at anchor",
    )
    b.assets.append(anchored)
    start = LatLon(46.5448, 31.3597)
    pos = destination(start, 235.0, nm_to_m(3.0))
    sog = 34.0
    cog = initial_bearing_deg(pos, anchored.pos)
    dets = []
    for k in range(6):
        tk = now - (5 - k) * 8
        p = destination(pos, cog, nm_to_m(sog * 0.514444 * (k - 5) * 8 / 1852.0 * -1))
        brg = initial_bearing_deg(cam.pos, p)
        rel = ((brg - cam.bearing_deg + 540) % 360) - 180
        dets.append(EoDetection(
            detection_id=f"eo-fast-{k}", camera_id=cam.camera_id, t=tk,
            u_px=cam.c_x_px + math.tan(math.radians(rel)) * cam.f_x_px,
            v_px=cam.c_y_px + 120, width_px=9, height_px=5,
            score=0.71, klass="wake", wake_len_px=40.0, visibility=0.45,
        ))
    b.extra_contacts.append(Contact(
        contact_id="EO-FAST-01", kind=ContactKind.EO_ONLY, last_t=now, last_pos=pos,
        last_sog_kn=sog, last_cog_deg=cog, observed_loa_m=8.0,
        eo_tracks=[(cam, EoTrack("eot-fast-01", cam.camera_id, dets))], night=True,
    ))
    b.handles["fast_contact_id"] = "EO-FAST-01"


def _vig_drifting_mine(b: _Build) -> None:
    now = b.day.end
    cam = b.cameras["CAM-ODESA-S"]
    pos = LatLon(45.83, 30.60)
    pred = b.env.predicted_drift(pos, now)
    b.extra_contacts.append(Contact(
        contact_id="EO-DRIFT-01", kind=ContactKind.EO_ONLY, last_t=now, last_pos=pos,
        last_sog_kn=round(pred.rate_kn, 2), last_cog_deg=round(pred.set_deg, 1),
        observed_loa_m=1.4,
        eo_tracks=[(cam, EoTrack("eot-drift", cam.camera_id, [
            EoDetection("eo-drift-0", cam.camera_id, now - 300, cam.c_x_px + 40,
                        cam.c_y_px + 30, 4, 3, 0.4, klass="debris", visibility=0.6),
            EoDetection("eo-drift-1", cam.camera_id, now, cam.c_x_px + 41,
                        cam.c_y_px + 30, 4, 3, 0.4, klass="debris", visibility=0.6),
        ]))], night=True,
    ))


def _vig_sts_transfer(b: _Build) -> None:
    """Two tankers alongside, 9 nm outside the designated anchorage."""

    a, c = 352001999, 352001777
    pos = LatLon(46.31, 31.30)
    t0 = b.hour(15.0)
    # inbound legs, then alongside until the day ends
    b.positions += _route_fixes(a, [LatLon(46.20, 31.55), pos], 8.0, b.hour(11.0),
                                dt_s=VIGNETTE_DT_S, seed=11, end_t=t0)
    b.positions += _route_fixes(c, [LatLon(46.44, 31.44), pos], 7.5, b.hour(11.5),
                                dt_s=VIGNETTE_DT_S, seed=12, end_t=t0)
    n = int((b.day.end - t0) / VIGNETTE_DT_S)
    for m in (a, c):
        for i in range(n):
            jit = 0.0016 * math.sin(i / 5.0) + 0.00025 * math.sin(i / 1.7)
            b.positions.append(AisPositionReport(
                mmsi=m, t=t0 + i * VIGNETTE_DT_S,
                lat=pos.lat + (0.0 if m == a else 0.00035) + jit * 0.4,
                lon=pos.lon + (0.0 if m == a else 0.00025) + jit * 0.3,
                sog_kn=0.3, cog_deg=180.0, heading_deg=180.0, nav_status=1,
                utc_second=7, position_accuracy=True, raim=True,
                raw_ref=f"ais:{m}:{int(t0 + i * VIGNETTE_DT_S)}",
            ))
    b.statics.append(_static(a, b.day.start, "MT KAPITAN VORONIN", SHIP_TYPE_TANKER, 250.0, 32.0,
                             imo=valid_imo(9256020), dest="FOR ORDERS"))
    b.statics.append(_static(c, b.day.start, "MT NEPTUN TRADER", SHIP_TYPE_TANKER, 260.0, 34.0,
                             imo=valid_imo(9256130)))
    b.handles["sts_pair"] = (f"AIS-{a}", f"AIS-{c}")


def _vig_gap_reappear(b: _Build) -> None:
    """A long silence with nothing to explain it, then a displaced reappearance."""

    m = 352004111
    route = [LatLon(46.28, 31.45), LatLon(46.05, 31.00), LatLon(45.60, 30.40),
             LatLon(45.20, 30.00), LatLon(44.90, 29.90), LatLon(44.60, 29.30),
             LatLon(44.00, 28.95)]
    b.positions += _route_fixes(m, route, 9.0, b.day.start, dt_s=VIGNETTE_DT_S, seed=21,
                                end_t=b.day.end, drop_windows=[(b.hour(1.0), b.hour(5.0))])
    # The silence is classified, not accused -- on its own it raises nothing.
    # What puts this hull in the queue is the identity it comes back wearing:
    # an IMO number that fails its own check digit, which no amount of jamming
    # can cause.
    b.statics.append(_static(m, b.day.start, "MT ARZU DENIZ", SHIP_TYPE_TANKER, 183.0, 27.0,
                             imo=9188011, dest="FOR ORDERS"))
    b.handles["stolen_cargo_mmsi"] = m


def _vig_identity_theft(b: _Build) -> None:
    """A second transmitter broadcasting a declared hull's identity, 90 nm away."""

    m = 271000999
    b.positions += _frozen_spoof_fixes(m, LatLon(46.56, 31.33), b.hour(9.0), 400)
    b.statics.append(_static(m, b.hour(9.0), "MV ANATOLIA", SHIP_TYPE_CARGO, 120.0, 20.0,
                             imo=valid_imo(9300030)))
    b.observed_loa[m] = 250.0
    b.note(f"AIS-{m}", "observed hull ~250 m vs declared LOA 120 m (MV ANATOLIA)")
    b.handles["spoofer_mmsi"] = m


def _vig_neighbourhood_spoof(b: _Build) -> None:
    """Five small craft snapped onto an exact ring, accuracy flags still clean.

    The shape is the tell: jamming degrades a neighbourhood untidily, a spoofer
    puts everyone on a circle. These hulls keep position_accuracy=True and a
    normal UTC second, which is what separates this from the jamming day.
    """

    centre = LatLon(46.45, 31.05)
    for i in range(5):
        m = 272500401 + i
        p = destination(centre, i * 72.0, nm_to_m(1.5))
        b.positions += _frozen_spoof_fixes(
            m, p, b.hour(13.0), 660, reported_sog_kn=7.5 + i * 0.4,
            reported_cog_deg=(40.0 + i * 15.0) % 360.0,
        )
        b.statics.append(_static(m, b.hour(13.0), f"FV PRICHAL {i + 1}", SHIP_TYPE_FISHING,
                                 22.0 + i, 6.5))


def _vig_ambient_jamming(b: _Build) -> None:
    """Fourteen hulls in the tuned NW pocket degrade together -- exculpatory."""

    centre = LatLon(45.95, 30.85)
    rng = random.Random(3001 + b.day.index)
    for i in range(14):
        m = 273345001 + i
        # Inside the tuned NW footprint (45.70-46.25N, 30.50-31.20E) and still
        # there when the jamming starts: a hull that steams out of the affected
        # cells before it freezes is not evidence of a shared cause.
        c = destination(centre, rng.uniform(0, 360), nm_to_m(rng.uniform(1, 7)))
        route = [c, destination(c, rng.uniform(20, 90), nm_to_m(14))]
        b.positions += _route_fixes(
            m, route, rng.uniform(6, 10), b.day.start, dt_s=VIGNETTE_DT_S, seed=i,
            utc_second=62, position_accuracy=False,
            freeze_after=b.hour(rng.uniform(0.8, 1.4)), hold_after_freeze_s=26 * 3600,
            end_t=b.day.end,
        )
        trawler = i % 2 == 0
        b.statics.append(_static(
            m, b.day.start, f"{'FV' if trawler else 'MV'} NEUTRAL {i + 1}",
            SHIP_TYPE_FISHING if trawler else SHIP_TYPE_CARGO,
            24.0 if trawler else 85.0, 7.0 if trawler else 14.0))
    b.handles["jammed_example_mmsi"] = 273345001


def _vig_defensive_silence(b: _Build) -> None:
    """A manifested hull goes dark mid-corridor. Expected here, not an alert."""

    m = 215881000
    b.positions = [p for p in b.positions if p.mmsi != m]
    route = _passage(_CORRIDOR_ROUTES[m], 12.0, b.day.end - b.day.start)
    b.positions += _route_fixes(
        m, route, 12.0, b.day.start, dt_s=BACKGROUND_DT_S, seed=31, end_t=b.day.end,
        drop_windows=[(b.hour(1.6), b.hour(3.4))],
    )


def _vig_receiver_coverage(b: _Build) -> None:
    """A gap out where the terrestrial receivers thin (south-west of 45.7N)."""

    m = 273990777
    route = [LatLon(45.55, 30.05), LatLon(45.20, 29.95), LatLon(44.90, 29.90),
             LatLon(44.62, 29.25), LatLon(44.20, 28.90), LatLon(43.70, 28.95)]
    b.positions += _route_fixes(
        m, route, 8.5, b.day.start, dt_s=VIGNETTE_DT_S, seed=41, end_t=b.day.end,
        drop_windows=[(b.hour(2.5), b.hour(6.0))],
    )
    b.statics.append(_static(m, b.day.start, "MV SULINA TRADER", SHIP_TYPE_CARGO, 88.0, 13.0))


def _vig_slot_collision(b: _Build) -> None:
    """Twenty-eight hulls at anchor; one goes quiet while the VHF slots are full."""

    centre = LatLon(46.4600, 31.1800)
    rng = random.Random(5005 + b.day.index)
    for i in range(28):
        m = 341880001 + i
        p = destination(centre, rng.uniform(0, 360), nm_to_m(rng.uniform(0.3, 2.9)))
        drops = [(b.hour(9.0), b.hour(10.2))] if i == 0 else None
        # riding at anchor: a slow swing, not a passage
        swing = [p, destination(p, rng.uniform(0, 360), nm_to_m(0.25))]
        b.positions += _route_fixes(
            m, _circuit(swing, 0.4, b.day.end - b.day.start), 0.4, b.day.start,
            dt_s=BACKGROUND_DT_S, seed=500 + i, end_t=b.day.end, drop_windows=drops,
        )
        b.statics.append(_static(
            m, b.day.start, f"MV ROADS {i + 1}", SHIP_TYPE_CARGO if i % 3 else SHIP_TYPE_TANKER,
            120.0 + i, 18.0 + i % 7))


def _vig_weather_deviation(b: _Build) -> None:
    """A manifested hull outside her buffer, set to leeward by wind and current."""

    m = 341210006
    b.positions = [p for p in b.positions if p.mmsi != m]
    route = [
        destination(p, 120.0, nm_to_m(6.0))
        for p in (LatLon(46.3602, 30.9084), LatLon(46.1119, 30.7039), LatLon(45.8101, 30.3797), LatLon(45.4903, 30.0377))
    ]
    b.positions += _route_fixes(m, _passage(route, 11.0, b.day.end - b.day.start), 11.0,
                                b.day.start, dt_s=BACKGROUND_DT_S, seed=61, end_t=b.day.end)
    t_ = next(t for t in b.transits if t.mmsi == m)
    b.statics.append(_static(m, b.day.start, t_.vessel_name, SHIP_TYPE_PASSENGER,
                             t_.declared_loa_m or 95.0, t_.declared_beam_m or 15.0,
                             imo=t_.imo, dest=t_.dest_port))


def _vig_cable_loiter(b: _Build) -> None:
    """A survey hull working a box beside the platform exclusion zone."""

    m = 273991234
    centre = LatLon(45.75, 30.50)          # ~2 nm off PLAT-BOYKO
    box = [
        centre,
        destination(centre, 45.0, nm_to_m(0.9)),
        destination(centre, 135.0, nm_to_m(1.2)),
        destination(centre, 225.0, nm_to_m(0.9)),
        centre,
    ]
    b.positions += _route_fixes(m, [LatLon(45.40, 30.20), centre], 9.0, b.hour(14.0),
                                dt_s=VIGNETTE_DT_S, seed=71, end_t=b.hour(18.0))
    b.positions += _route_fixes(m, _circuit(box, 4.0, 6 * 3600), 4.0, b.hour(18.0),
                                dt_s=VIGNETTE_DT_S, seed=72, end_t=b.day.end)
    b.statics.append(_static(m, b.day.start, "SV MERIDIAN SURVEYOR", SHIP_TYPE_SURVEY, 68.0, 14.0))


def _vig_zone_approach(b: _Build) -> None:
    """A laden merchant off-corridor, standing into a declared mine danger area."""

    m = 636020117
    b.positions = [p for p in b.positions if p.mmsi != m]
    # The declared mine danger area, well offshore -- it used to sit inland
    # behind the Budjak coast, taking the hull standing into it with it.
    # 120 deg means the run-in comes off the open sea and crosses the corridor
    # on its way in, which is what "off-corridor" is meant to look like.
    mda = LatLon(45.85, 30.80)
    start = destination(mda, 120.0, nm_to_m(17.0))
    end = destination(mda, 120.0, nm_to_m(10.5))
    b.positions += _route_fixes(m, [start, end], 8.0, b.hour(16.0), dt_s=VIGNETTE_DT_S,
                                seed=81, end_t=b.day.end)


def _vig_frozen_motion(b: _Build) -> None:
    """Way on reported from a fix that has not moved. No interference here."""

    m = 272700808
    b.positions += _route_fixes(m, [LatLon(46.05, 31.45), LatLon(46.15, 31.30)], 8.0,
                                b.hour(7.0), dt_s=VIGNETTE_DT_S, seed=91, end_t=b.hour(12.0))
    b.positions += _frozen_spoof_fixes(m, LatLon(46.15, 31.30), b.hour(12.0), 700,
                                       reported_sog_kn=8.0, reported_cog_deg=310.0)
    b.statics.append(_static(m, b.day.start, "TUG SVITANOK", SHIP_TYPE_TUG, 34.0, 11.0))


_VIGNETTE_FN = {
    "fast-contact": _vig_fast_contact,
    "drifting-mine": _vig_drifting_mine,
    "sts-transfer": _vig_sts_transfer,
    "gap-reappear": _vig_gap_reappear,
    "identity-theft": _vig_identity_theft,
    "neighbourhood-spoof": _vig_neighbourhood_spoof,
    "ambient-jamming": _vig_ambient_jamming,
    "defensive-silence": _vig_defensive_silence,
    "receiver-coverage": _vig_receiver_coverage,
    "slot-collision": _vig_slot_collision,
    "weather-deviation": _vig_weather_deviation,
    "cable-loiter": _vig_cable_loiter,
    "zone-approach": _vig_zone_approach,
    "frozen-motion": _vig_frozen_motion,
}


# --------------------------------------------------------------------------
# scene assembly
# --------------------------------------------------------------------------

def _day_geofences(day: Day):
    """The standing geofences, with the NAVTEX warning in force on this day.

    A warning whose validity window sits a month in the past is not in force,
    and the drifting-object vignette leans on it being live.
    """

    gf = _geofences()
    offset = day.end - NOW
    for i, z in enumerate(gf.zones):
        if z.in_force_from is None and z.in_force_to is None:
            continue
        gf.zones[i] = replace(
            z,
            in_force_from=None if z.in_force_from is None else z.in_force_from + offset,
            in_force_to=None if z.in_force_to is None else z.in_force_to + offset,
        )
    return gf


def build_month_scene(at: float | None = None, *, seed: int = 7) -> ScenarioBundle:
    """Build and score one day of the demo month.

    ``at`` is any instant inside the day wanted; ``None`` means the last day.
    The window is that whole UTC day and the scene instant is its end, so the
    queue, the ledger and the cards belong to a day rather than to a month.
    """

    day = day_for(at, seed=seed)
    manifest, transits = _day_manifest(day)
    b = _Build(
        day=day,
        rng=random.Random(seed * 31 + day.index),
        manifest=manifest,
        transits=transits,
        gf=_day_geofences(day),
        env=EnvironmentField(
            current=DriftVector(set_deg=210.0, rate_kn=0.6),
            wind=DriftVector(set_deg=235.0, rate_kn=13.0),
        ),
        cameras=_cameras(),
    )

    _background(b)
    _harbour_traffic(b)
    if day.vignette:
        _VIGNETTE_FN[day.vignette](b)

    # The window is the day: a hull that sailed before it opened joins the
    # picture mid-lane rather than dragging yesterday's track behind it.
    b.positions = [p for p in b.positions if day.start <= p.t <= day.end]
    feed = AisFeed(positions=b.positions, statics=b.statics)
    # The denial region is an event, not scenery: it exists on the day the
    # jamming cluster is there to be exculpated by it, and not otherwise.
    interference = _interference_field(
        day.start, day.end, 1800.0, nw_footprint=(day.vignette == "ambient-jamming"),
    )

    def coverage_fn(pos: LatLon, t: float) -> float:
        # NW Black Sea terrestrial coverage thins toward the SW end of the corridor
        return 0.7 if pos.lat < 45.7 else 0.15

    def density_fn(pos: LatLon, t: float, mmsi: int) -> int:
        n = 0
        for series in feed.by_mmsi().values():
            for r in series:
                if abs(r.t - t) < 300 and m_to_nm(haversine_m(r.pos, pos)) < 30:
                    n += 1
                    break
        return n

    def manifest_silence_fn(mmsi: int, t: float, pos: LatLon) -> bool:
        return manifest.is_manifested(mmsi, t) and b.gf.corridors[0].deviation_nm(pos) < 6.0

    tracks = TrackEngine(
        coverage_fn=coverage_fn,
        density_fn=density_fn,
        manifest_silence_fn=manifest_silence_fn,
    ).build(feed)

    now = day.end
    night = _is_night((44.0, 28.5, 47.0, 41.5), now)
    contacts: list[Contact] = []
    for mmsi, tr in tracks.items():
        lp = tr.point_at(now) or tr.last_point
        mm = manifest.match(mmsi=mmsi, at=now)
        cid = f"AIS-{mmsi}"
        contacts.append(Contact(
            contact_id=cid,
            kind=ContactKind.AIS_ONLY,
            last_t=lp.t,
            last_pos=lp.pos,
            last_sog_kn=lp.derived_sog_kn,
            last_cog_deg=lp.derived_cog_deg,
            mmsi=mmsi,
            imo=tr.static.imo if tr.static else None,
            name=tr.static.name if tr.static else None,
            observed_loa_m=b.observed_loa.get(mmsi),
            track=tr,
            manifest=mm,
            associated_ais=(mm is not None),
            night=night,
            notes=list(b.notes.get(cid, ())),
        ))
    for c in b.extra_contacts:
        c.night = night
        c.notes.extend(b.notes.get(c.contact_id, ()))
        contacts.append(c)

    scene = Scene(
        now=now,
        aoi_name="Black Sea",
        tracks=tracks,
        contacts=contacts,
        manifest=manifest,
        geofences=b.gf,
        interference=interference,
        environment=b.env,
        cameras=b.cameras,
        protected_assets=b.assets,
        ports=BASIN_PORTS,
        occupied_ports=OCCUPIED_PORTS,
    )
    return ScenarioBundle(scene=scene, feed=feed, **b.handles)
