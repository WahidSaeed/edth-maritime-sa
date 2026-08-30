"""Black Sea scenes: seeded-synthetic, live, and archived.

Three builders, one :class:`~maritime_sa.scene.Scene` shape:

``build_watch_scene``
    The reproducible synthetic scenario. Build plan Section 7 (demo script)
    and Section 9 (real vs simulated) -- the coastal EO/thermal feed, the
    declared transit manifest reconstructed from public arrival data, some
    vessel metadata, and the fast-contact scenario, wired so the whole
    pipeline runs with no API keys and no network. It is also the labelled
    set the retro-validation harness scores against, so it is seeded and
    must stay byte-identical.

``build_live_scene``
    The same scene assembled from real feeds over a window ending now --
    AIS from ``aisstream.io``, the ambient GNSS interference field from live
    ADS-B integrity, currents and wind from Open-Meteo.

``build_archive_scene``
    The same again for a window in the past -- AIS replayed from the local
    recording store, interference from ``gpsjam.org``'s daily tiles,
    environment from the Open-Meteo reanalysis, AIS-derived events from
    Global Fishing Watch.

The connectors live in :mod:`maritime_sa.sources`; each decides for itself
whether a window is live or historical. Layers with no free real source --
the coastal EO feed, and the declared manifest unless the operator supplies
one -- stay unavailable in the two real modes rather than being faked, and
say so through :class:`~maritime_sa.sources.base.Provenance`. That is build
plan Section 9 enforced at runtime instead of on a slide.

The area of interest is the whole basin: the NW shelf off Odesa where the
scored vignettes play out (fast contact, identity spoof, jamming cluster,
STS, drifting mine, clean transits), plus the basin-wide context around
them -- the Constanta/Bosphorus and Caucasus shipping lanes, ~16 ports from
Izmail to Batumi, coastal EO sites on the Romanian, Turkish and Georgian
shores, and the historical Black Sea GNSS-interference climatology.

``historical_incident`` gives a past strike window for forensic mode.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .ais import AisFeed, AisPositionReport, AisStaticReport, confesses_gnss_trouble
from .contacts import Contact, ContactKind, ProtectedAsset
from .environment import DriftVector, EnvironmentField
from .eo import Camera, EoDetection, EoTrack
from .forensic import Incident, IncidentType, Sentinel1Pass
from .geodesy import (
    LatLon,
    destination,
    distance_to_polyline_m,
    haversine_m,
    initial_bearing_deg,
    m_to_nm,
    nm_to_m,
)
from .geofence import Corridor, GeofenceSet, Zone, ZoneKind, circle_polygon
from .interference import CellObs, InterferenceField
from .manifest import DeclaredTransit, Manifest
from .scene import Scene
from .sources.base import SourceReport
from .tracks import CoverageFn, DensityFn, Track, TrackEngine

if TYPE_CHECKING:   # connectors are imported lazily; the offline path never needs them
    from .sources.base import Provenance, Window
    from .sources.gfw import DerivedEvent

BASE_T = 1_752_800_000.0            # arbitrary fixed epoch for reproducibility
WINDOW_S = 6 * 3600
NOW = BASE_T + 5 * 3600

# Corridor centreline: Odesa/Pivdennyi approaches, then SW along the coast
# toward the Romanian TSS off Sulina. Declared, published geometry. This is
# the humanitarian grain corridor and stays corridors[0] -- the fallback the
# deviation detector uses when a transit names no corridor.
# Every waypoint below is verified against a land mask, waypoints *and* the
# legs between them: two points can each be in water while the straight line
# joining them crosses a headland, which is how this centreline used to run
# overland across the Budjak coast between the Dniester liman and the Danube
# delta. tests/test_geography.py re-runs that check on the whole demo month.
CORRIDOR_CENTRELINE = (
    LatLon(46.52, 31.00),
    LatLon(46.30, 30.85),
    LatLon(46.00, 30.60),
    LatLon(45.55, 30.05),
    LatLon(45.20, 29.95),
)
CORRIDOR_HALF_WIDTH_NM = 3.0

# Basin-wide shipping lanes. Not declared corridors in the Ukrainian-Navy
# sense -- just the standard routes the rest of the basin's traffic runs, so
# a manifested hull far from its lane still reads as "off route" rather than
# being scored against the Odesa corridor 150 nm away.
CONSTANTA_BOSPHORUS_CENTRELINE = (
    LatLon(44.90, 29.90),   # east of the Danube delta, which reaches 29.66E
    LatLon(44.60, 29.30),
    LatLon(44.12, 28.72),
    LatLon(43.55, 28.95),
    LatLon(42.60, 29.05),
    LatLon(41.55, 29.10),
    LatLon(41.29, 29.14),
)
BOSPHORUS_CAUCASUS_CENTRELINE = (
    LatLon(41.29, 29.14),
    LatLon(41.90, 31.60),
    LatLon(42.80, 34.30),
    LatLon(43.90, 36.60),
    LatLon(44.62, 37.78),
)
# North of the Sinop headland, which reaches 42.10N around 35.0E -- the old
# 41.75N/34.00E waypoint sat inland in Kastamonu.
GEORGIA_BOSPHORUS_CENTRELINE = (
    LatLon(41.68, 41.55),
    LatLon(41.90, 38.50),
    LatLon(42.40, 35.00),
    LatLon(42.30, 33.00),
    LatLon(41.75, 31.00),
    LatLon(41.29, 29.14),
)
BASIN_HALF_WIDTH_NM = 4.0

# Major basin ports (name -> lat, lon), context for the map and the
# gap-then-reappear geometry check. The occupied subset is broken out below.
BASIN_PORTS = {
    "Izmail": (45.351, 28.836),
    "Reni": (45.458, 28.283),
    "Odesa": (46.487, 30.740),
    "Chornomorsk": (46.300, 30.657),
    "Pivdennyi": (46.622, 31.020),
    "Constanta": (44.170, 28.655),
    "Varna": (43.198, 27.920),
    "Burgas": (42.492, 27.482),
    "Bosphorus North": (41.238, 29.130),
    "Zonguldak": (41.452, 31.792),
    "Samsun": (41.310, 36.330),
    "Trabzon": (41.004, 39.740),
    "Batumi": (41.652, 41.636),
    "Poti": (42.150, 41.670),
    "Novorossiysk": (44.720, 37.790),
    "Sevastopol": (44.615, 33.530),
    "Berdiansk": (46.755, 36.790),
    "Mariupol": (47.100, 37.550),
}

# GNSS interference footprint (Section 4C ambient field). ~14 tracks inside
# degrade together; one lone hull elsewhere is the adversary.
INTERFERENCE_POLY = (
    LatLon(46.20, 30.55),
    LatLon(46.20, 31.15),
    LatLon(45.75, 31.15),
    LatLon(45.75, 30.55),
)

OCCUPIED_PORTS = {
    "Sevastopol": (44.615, 33.530),
    "Berdiansk": (46.755, 36.790),
    "Mariupol": (47.100, 37.550),
}


# --------------------------------------------------------------------------
# track synthesis
# --------------------------------------------------------------------------

def valid_imo(seed7: int) -> int:
    """Return a 7-digit IMO number with a correct trailing check digit.

    ``seed7`` supplies the first six digits (its own last digit is replaced by
    the computed check digit).
    """

    six = f"{seed7:07d}"[:6]
    digits = [int(c) for c in six]
    check = sum(d * w for d, w in zip(digits, range(7, 1, -1))) % 10
    return int(six + str(check))


def _route_fixes(
    mmsi: int,
    waypoints: list[LatLon],
    speed_kn: float,
    t_start: float,
    *,
    dt_s: float = 60.0,
    jitter_m: float = 12.0,
    colored: bool = True,
    seed: int = 0,
    utc_second: int | None = None,
    position_accuracy: bool | None = True,
    freeze_after: float | None = None,
    hold_after_freeze_s: float = 4 * 3600,
    end_t: float | None = None,
    drop_windows: list[tuple[float, float]] | None = None,
) -> list[AisPositionReport]:
    """Walk a polyline at ``speed_kn`` emitting an AIS fix every ``dt_s``.

    ``colored`` adds AR(1) position noise (real GNSS jitter, lag-1 ~0.85);
    ``colored=False`` gives white noise, a synthetic-track fingerprint.
    ``freeze_after`` holds the reported position constant while time advances
    (a jammed frozen position); reporting then continues for
    ``hold_after_freeze_s``. ``drop_windows`` blanks reception to create
    classifiable gaps.
    """

    rng = random.Random(seed)
    out: list[AisPositionReport] = []
    # total nominal steaming time along the polyline
    total_m = sum(haversine_m(a, b) for a, b in zip(waypoints, waypoints[1:]))
    nominal_end = t_start + total_m / max(speed_kn * 0.514444, 0.01)
    hard_end = end_t if end_t is not None else nominal_end
    if freeze_after is not None:
        hard_end = min(hard_end, freeze_after) + hold_after_freeze_s

    err_e = err_n = 0.0
    frozen_pos: LatLon | None = None
    t = t_start
    while t <= hard_end:
        along = (t - t_start) * speed_kn * 0.514444
        if freeze_after is not None and t >= freeze_after:
            if frozen_pos is None:
                frozen_pos = _walk(waypoints, min(along, total_m))
            report_pos, cog, sog, utc = frozen_pos, _course_at(waypoints, total_m), 0.0, 62
        elif along >= total_m:
            break
        else:
            clean = _walk(waypoints, along)
            if colored:
                err_e = 0.85 * err_e + rng.gauss(0, jitter_m * 0.4)
                err_n = 0.85 * err_n + rng.gauss(0, jitter_m * 0.4)
            else:
                err_e, err_n = rng.gauss(0, jitter_m), rng.gauss(0, jitter_m)
            report_pos = destination(destination(clean, 90.0, err_e), 0.0, err_n)
            cog, sog, utc = _course_at(waypoints, along), speed_kn, utc_second
        if not (drop_windows and any(w0 <= t <= w1 for w0, w1 in drop_windows)):
            out.append(
                AisPositionReport(
                    mmsi=mmsi, t=t, lat=report_pos.lat, lon=report_pos.lon,
                    sog_kn=sog, cog_deg=cog, heading_deg=cog, nav_status=0,
                    utc_second=utc, position_accuracy=position_accuracy, raim=False,
                    raw_ref=f"ais:{mmsi}:{int(t)}",
                )
            )
        t += dt_s
    return out


def _walk(waypoints: list[LatLon], dist_m: float) -> LatLon:
    """Position ``dist_m`` along the polyline."""

    if dist_m <= 0:
        return waypoints[0]
    for a, b in zip(waypoints, waypoints[1:]):
        seg = haversine_m(a, b)
        if dist_m <= seg:
            return destination(a, initial_bearing_deg(a, b), dist_m)
        dist_m -= seg
    return waypoints[-1]


def _course_at(waypoints: list[LatLon], dist_m: float) -> float:
    acc = 0.0
    for a, b in zip(waypoints, waypoints[1:]):
        seg = haversine_m(a, b)
        if dist_m <= acc + seg or (a, b) == (waypoints[-2], waypoints[-1]):
            return initial_bearing_deg(a, b)
        acc += seg
    return initial_bearing_deg(waypoints[0], waypoints[-1])


def _frozen_spoof_fixes(
    mmsi: int, centre: LatLon, t_start: float, n: int, *, dt_s: float = 60.0,
    reported_sog_kn: float = 12.0, reported_cog_deg: float = 26.0,
) -> list[AisPositionReport]:
    """A synthetic track: position snapped to a coarse grid and frozen, zero
    jitter, while the transponder still reports way on. Trips the frozen-
    position test, the LSB test, the jitter test and the velocity-contradicted
    test (Section 4C) -- and, being in a clean cell, the neighbourhood test."""

    lat = round(centre.lat, 3)
    lon = round(centre.lon, 3)
    return [
        AisPositionReport(
            mmsi=mmsi, t=t_start + i * dt_s, lat=lat, lon=lon,
            sog_kn=reported_sog_kn, cog_deg=reported_cog_deg, heading_deg=reported_cog_deg,
            nav_status=0, utc_second=5, position_accuracy=True, raim=True,
            raw_ref=f"ais:{mmsi}:{int(t_start + i * dt_s)}",
        )
        for i in range(n)
    ]


# --------------------------------------------------------------------------
# scene assembly
# --------------------------------------------------------------------------

@dataclass(slots=True)
class ScenarioBundle:
    """A built scene plus its feed.

    The vignette ids are the seeded scenario's demo handles and are ``None``
    for a live or archived scene, which has no planted cases. ``provenance``
    is the reverse: ``None`` for the seeded scenario, and for a real scene
    the per-layer record of what was actually fetched and what degraded.
    """

    scene: Scene
    feed: AisFeed
    spoofer_mmsi: int | None = None
    jammed_example_mmsi: int | None = None
    fast_contact_id: str | None = None
    sts_pair: tuple[str, str] | None = None
    stolen_cargo_mmsi: int | None = None
    provenance: "Provenance | None" = None
    derived_events: list["DerivedEvent"] = field(default_factory=list)

    @property
    def is_synthetic(self) -> bool:
        return self.provenance is None


def _geofences() -> GeofenceSet:
    gf = GeofenceSet()
    # ODESA-SW-01 stays first: it is the declared humanitarian corridor and
    # the deviation detector's fallback.
    gf.corridors.append(
        Corridor("ODESA-SW-01", CORRIDOR_CENTRELINE, CORRIDOR_HALF_WIDTH_NM)
    )
    gf.corridors.extend(
        [
            Corridor("CONSTANTA-BOSPHORUS", CONSTANTA_BOSPHORUS_CENTRELINE, BASIN_HALF_WIDTH_NM),
            Corridor("BOSPHORUS-CAUCASUS", BOSPHORUS_CAUCASUS_CENTRELINE, BASIN_HALF_WIDTH_NM),
            Corridor("GEORGIA-BOSPHORUS", GEORGIA_BOSPHORUS_CENTRELINE, BASIN_HALF_WIDTH_NM),
        ]
    )
    gf.zones.extend(
        [
            Zone(
                "MDA-ODESA-S",
                ZoneKind.MINE_DANGER,
                tuple(circle_polygon(LatLon(45.85, 30.80), 6.0)),
                name="Mine danger area S of the corridor",
                source="Ukrainian Navy corridor declaration",
            ),
            Zone(
                "NAVTEX-2647",
                ZoneKind.NAVTEX_WARNING,
                tuple(circle_polygon(LatLon(45.82, 30.62), 5.0)),
                name="NAVAREA III 2647/26",
                text="DRIFTING MINE REPORTED VICINITY 4549N 03037E. WIDE BERTH REQUESTED.",
                in_force_from=BASE_T - 12 * 3600,
                in_force_to=BASE_T + 48 * 3600,
                source="Turkish NAVAREA III broadcast",
            ),
            Zone(
                "ANCH-PIVDENNYI",
                ZoneKind.ANCHORAGE,
                tuple(circle_polygon(LatLon(46.4600, 31.1800), 3.2)),
                name="Pivdennyi designated anchorage",
                source="USPA",
            ),
            Zone(
                "PLAT-BOYKO",
                ZoneKind.PLATFORM_EXCLUSION,
                tuple(circle_polygon(LatLon(45.72, 30.48), 2.0)),
                name="Boyko Towers exclusion zone",
                source="OSM + Sentinel imagery",
            ),
            Zone(
                "APPR-PIVDENNYI",
                ZoneKind.PORT_APPROACH,
                tuple(circle_polygon(LatLon(46.4850, 31.1600), 5.0)),
                name="Pivdennyi port approach",
                source="OpenSeaMap",
            ),
            # --- basin context zones ---
            Zone(
                "APPR-CONSTANTA",
                ZoneKind.PORT_APPROACH,
                tuple(circle_polygon(LatLon(44.15, 28.72), 6.0)),
                name="Constanta port approach",
                source="OpenSeaMap",
            ),
            Zone(
                "ANCH-CONSTANTA",
                ZoneKind.ANCHORAGE,
                tuple(circle_polygon(LatLon(44.12, 28.78), 4.0)),
                name="Constanta designated anchorage",
                source="Romanian Naval Authority",
            ),
            Zone(
                "APPR-BOSPHORUS-N",
                ZoneKind.PORT_APPROACH,
                tuple(circle_polygon(LatLon(41.30, 29.13), 7.0)),
                name="Bosphorus north traffic-separation approach",
                source="Turkish Straits VTS",
            ),
            Zone(
                "RESTR-ZMIINYI",
                ZoneKind.RESTRICTED,
                tuple(circle_polygon(LatLon(45.253, 30.207), 8.0)),
                name="Zmiinyi (Snake) Island restricted area",
                source="Ukrainian Navy notice to mariners",
            ),
        ]
    )
    return gf


def _cameras() -> dict[str, Camera]:
    """The coastal EO/thermal sites, keyed by id.

    Real surveyed positions and mounting geometry -- these are the sites a
    deployment would actually have. Whether any *imagery* is flowing is a
    separate question: the seeded scenario wires detections onto the two
    Odesa-approach cameras, and the live and archived scenes carry the sites
    with no detections at all, because no public feed serves them (build
    plan Section 9, "simulated: the coastal EO/thermal feed").
    """

    cams = [
        Camera(camera_id="CAM-PIVDENNYI-E", pos=LatLon(46.615, 31.010), height_m=42.0,
               bearing_deg=95.0, hfov_deg=40.0, image_width_px=1920, image_height_px=1080,
               is_thermal=True),
        Camera(camera_id="CAM-ODESA-S", pos=LatLon(46.470, 30.760), height_m=55.0,
               bearing_deg=180.0, hfov_deg=45.0, image_width_px=1920, image_height_px=1080),
        Camera(camera_id="CAM-ZMIINYI-E", pos=LatLon(45.253, 30.210), height_m=28.0,
               bearing_deg=110.0, hfov_deg=50.0, image_width_px=1920, image_height_px=1080,
               is_thermal=True),
        Camera(camera_id="CAM-CONSTANTA-E", pos=LatLon(44.170, 28.660), height_m=38.0,
               bearing_deg=90.0, hfov_deg=45.0, image_width_px=1920, image_height_px=1080),
        Camera(camera_id="CAM-BOSPHORUS-N", pos=LatLon(41.245, 29.130), height_m=60.0,
               bearing_deg=15.0, hfov_deg=40.0, image_width_px=1920, image_height_px=1080,
               is_thermal=True),
        Camera(camera_id="CAM-BATUMI-W", pos=LatLon(41.652, 41.640), height_m=45.0,
               bearing_deg=250.0, hfov_deg=45.0, image_width_px=1920, image_height_px=1080),
    ]
    return {c.camera_id: c for c in cams}


def _manifest() -> tuple[Manifest, list[DeclaredTransit]]:
    t = BASE_T
    transits = [
        DeclaredTransit("CRV-2601", 636020115, valid_imo(9411010), "MV KATERYNA", "Liberia", 190.0, 32.0,
                        "Pivdennyi", "Constanta", t - 3600, t + 6 * 3600, "ODESA-SW-01",
                        cargo="grain", crew=21, laden=True),
        DeclaredTransit("CRV-2602", 215881000, valid_imo(9600020), "MV BLACK SWAN", "Malta", 179.0, 28.0,
                        "Chornomorsk", "Bosphorus N", t - 2 * 3600, t + 5 * 3600, "ODESA-SW-01",
                        cargo="corn", crew=19, laden=True),
        DeclaredTransit("CRV-2603", 271000445, valid_imo(9300030), "MV ANATOLIA", "Turkey", 120.0, 20.0,
                        "Izmail", "Tekirdag", t - 4 * 3600, t + 3 * 3600, "ODESA-SW-01",
                        cargo="steel", crew=14, laden=True),
        DeclaredTransit("CRV-2604", 636020117, valid_imo(9411040), "MV DANUBE STAR", "Liberia", 199.0, 32.0,
                        "Reni", "Alexandria", t - 3600, t + 7 * 3600, "ODESA-SW-01",
                        cargo="wheat", crew=22, laden=True),
        DeclaredTransit("CRV-2605", 248001222, valid_imo(9500050), "MV HELLAS PRIDE", "Malta", 185.0, 30.0,
                        "Odesa", "Port Said", t, t + 8 * 3600, "ODESA-SW-01",
                        cargo="sunflower oil", crew=20, laden=True),
        DeclaredTransit("CRV-2606", 341210006, valid_imo(9200060), "MV SEA JASMINE", "St Kitts and Nevis", 95.0, 15.0,
                        "Chornomorsk", "Varna", t - 90 * 60, t + 4 * 3600, "ODESA-SW-01",
                        cargo="general", crew=12, laden=False),
        # --- basin traffic on the other lanes: routine, manifested, on-route ---
        DeclaredTransit("BSN-3101", 237704000, valid_imo(9401110), "MV AEGEAN CARRIER", "Greece", 179.0, 30.0,
                        "Constanta", "Bosphorus N", t - 3 * 3600, t + 4 * 3600, "CONSTANTA-BOSPHORUS",
                        cargo="grain", crew=20, laden=True),
        DeclaredTransit("BSN-3102", 209884000, valid_imo(9502220), "MV LIMASSOL PINE", "Cyprus", 190.0, 32.0,
                        "Bosphorus N", "Constanta", t - 2 * 3600, t + 5 * 3600, "CONSTANTA-BOSPHORUS",
                        cargo="containers", crew=18, laden=True),
        DeclaredTransit("BSN-3103", 636092110, valid_imo(9333330), "MV PONTUS TRADER", "Liberia", 199.0, 32.0,
                        "Bosphorus N", "Novorossiysk", t - 4 * 3600, t + 6 * 3600, "BOSPHORUS-CAUCASUS",
                        cargo="ballast", crew=21, laden=False),
        DeclaredTransit("BSN-3104", 372440000, valid_imo(9444440), "MV COLCHIS DAWN", "Panama", 185.0, 30.0,
                        "Batumi", "Bosphorus N", t - 5 * 3600, t + 3 * 3600, "GEORGIA-BOSPHORUS",
                        cargo="manganese ore", crew=19, laden=True),
        DeclaredTransit("BSN-3105", 271045500, valid_imo(9355550), "MV KARADENIZ", "Turkey", 120.0, 20.0,
                        "Samsun", "Bosphorus N", t - 90 * 60, t + 4 * 3600, "GEORGIA-BOSPHORUS",
                        cargo="general", crew=13, laden=True),
        DeclaredTransit("BSN-3106", 240925000, valid_imo(9466660), "MV THRACIAN SEA", "Greece", 176.0, 28.0,
                        "Varna", "Bosphorus N", t - 2 * 3600, t + 3 * 3600, "CONSTANTA-BOSPHORUS",
                        cargo="fertiliser", crew=17, laden=True),
    ]
    return Manifest(transits), transits


# AIS message-5 ship-and-cargo type codes for the seeded hulls. The code is
# what a transponder *broadcasts*, so it is identity evidence like the name
# and the IMO -- an impostor picks its own. It drives the vessel class the
# console draws (maritime_sa.ais.classify_ship_type); it feeds no detector.
SHIP_TYPE_CARGO = 70
SHIP_TYPE_TANKER = 80
SHIP_TYPE_PASSENGER = 60
SHIP_TYPE_FISHING = 30

# Cargoes that mean a tanker rather than a dry-cargo hull.
_LIQUID_CARGOES = {"sunflower oil", "crude", "fuel oil", "diesel"}


def _ship_type_for(transit: DeclaredTransit) -> int:
    """The type code a manifested hull would broadcast, from its cargo."""

    if transit.cargo and transit.cargo.lower() in _LIQUID_CARGOES:
        return SHIP_TYPE_TANKER
    # MV KARADENIZ runs the Samsun coastal route as a ro-pax: general freight
    # on a passenger ferry, which is the normal hull for that trade.
    if transit.vessel_name == "MV KARADENIZ":
        return SHIP_TYPE_PASSENGER
    return SHIP_TYPE_CARGO


def _in_nw_vignette_pocket(lat: float, lon: float) -> bool:
    """The tuned NW-shelf pocket that carries the scored interference vignettes
    (the ~14-hull jamming cluster, the calm cell the lone spoofer sits in).
    The basin climatology overlay stays out of it so those cases are
    byte-identical to the single-AOI scenario."""

    return 45.35 <= lat <= 46.95 and 29.9 <= lon <= 31.85


def _interference_field(
    t0: float | None = None, t1: float | None = None, step_s: float = 900.0,
    *, nw_footprint: bool = True,
) -> InterferenceField:
    """The ambient field over a time span.

    The span is a parameter because an observation is stamped with the instant
    it was made: a field laid down over the seeded scene's six hours samples as
    "unknown" anywhere else on the clock, which is correct behaviour and the
    reason the demo month asks for its own span. The defaults reproduce the
    seeded scene exactly.
    """

    t0 = BASE_T if t0 is None else t0
    t1 = (BASE_T + WINDOW_S + 3600) if t1 is None else t1
    field = InterferenceField()

    # --- basin-wide GNSS-interference climatology --------------------
    # Historical Black Sea pattern (interference.py: "published emitter
    # locations, Black Sea interference climatology"): a persistent elevated
    # band over occupied Crimea, the Kerch strait and the eastern basin;
    # a low background elsewhere. Laid first so the tuned NW cells below win.
    clat = 40.5
    while clat <= 47.5 + 1e-9:
        clon = 27.5
        while clon <= 42.0 + 1e-9:
            if not _in_nw_vignette_pocket(clat, clon):
                eastern = clon >= 33.0
                obs = (
                    CellObs(
                        adsb_frac_low_nic=0.28, adsb_aircraft_count=5,
                        ais_frac_utc_ge60=0.16, ais_reception_count=10,
                        behavioural_frac_frozen=0.22, prior_climatology=0.35,
                    )
                    if eastern
                    else CellObs(behavioural_frac_frozen=0.05, prior_climatology=0.12)
                )
                step = t0
                while step <= t1:
                    field.observe(clat, clon, step, obs)
                    step += step_s
            clon += 0.5
        clat += 0.5

    # --- the tuned NW-shelf footprint: ~14 tracks inside degrade together --
    # Optional, because a denial region that is always on is scenery rather
    # than an event: the demo month lays it down only on the day the jamming
    # cluster is there to be exculpated by it.
    if nw_footprint:
        lat0, lat1 = 45.70, 46.25
        lon0, lon1 = 30.50, 31.20
        lat = lat0
        while lat <= lat1:
            lon = lon0
            while lon <= lon1:
                step = t0
                while step <= t1:
                    field.observe(
                        lat, lon, step,
                        CellObs(
                            adsb_frac_low_nic=0.72,
                            adsb_aircraft_count=11,
                            ais_frac_utc_ge60=0.63,
                            ais_reception_count=34,
                            behavioural_frac_frozen=0.55,
                            prior_climatology=0.35,
                        ),
                    )
                    step += step_s
                lon += 0.25
            lat += 0.25
    # a calm cell well NE of the footprint, where the lone spoofer sits
    for step_i in range(0, int((t1 - t0) / step_s) + 1):
        field.observe(
            46.62, 31.35, t0 + step_i * step_s,
            CellObs(adsb_frac_low_nic=0.03, adsb_aircraft_count=9,
                    ais_frac_utc_ge60=0.02, ais_reception_count=25,
                    behavioural_frac_frozen=0.02, prior_climatology=0.05),
        )
    return field


def build_watch_scene(seed: int = 7) -> ScenarioBundle:
    rng = random.Random(seed)
    gf = _geofences()
    manifest, transits = _manifest()
    env = EnvironmentField(
        current=DriftVector(set_deg=210.0, rate_kn=0.6),
        wind=DriftVector(set_deg=235.0, rate_kn=13.0),
    )

    positions: list[AisPositionReport] = []
    statics: list[AisStaticReport] = []

    # --- manifested merchants along the corridor -------------------
    manifest_routes = {
        # Carried across from the old centreline by along-track/cross-track
        # position, not re-drawn: each hull keeps the offset from the corridor
        # it had before, which is what the deviation detector reads.
        636020115: [LatLon(46.4979, 31.0686), LatLon(46.3306, 30.8639), LatLon(45.9671, 30.5703), LatLon(45.6961, 30.2227)],
        215881000: [LatLon(46.2420, 30.8519), LatLon(45.9678, 30.5607), LatLon(45.6201, 30.1180), LatLon(45.2476, 29.9565)],
        271000445: [LatLon(46.2120, 30.8192), LatLon(45.9279, 30.5178), LatLon(45.5783, 30.0846), LatLon(45.2274, 29.9421)],
        636020117: [LatLon(46.5002, 31.0013), LatLon(46.2102, 30.7805), LatLon(45.8861, 30.4844), LatLon(45.5687, 30.1318)],
        248001222: [LatLon(46.4549, 30.9765), LatLon(46.3089, 30.8561), LatLon(46.0126, 30.6079), LatLon(45.7379, 30.2561)],
    }
    for t_ in transits:
        if t_.mmsi not in manifest_routes:
            continue
        # a couple of them go defensively dark mid-corridor (expected here)
        drops = None
        if t_.mmsi in (215881000, 636020117):
            g0 = BASE_T + rng.uniform(1.4, 2.2) * 3600
            drops = [(g0, g0 + rng.uniform(35, 55) * 60)]
        speed = rng.uniform(10.5, 13.5)
        positions += _route_fixes(
            t_.mmsi, manifest_routes[t_.mmsi], speed, BASE_T,
            seed=seed + t_.mmsi % 997, drop_windows=drops, end_t=NOW,
        )
        statics.append(
            AisStaticReport(
                mmsi=t_.mmsi, t=BASE_T, imo=t_.imo, name=t_.vessel_name,
                ship_type=_ship_type_for(t_),
                to_bow_m=(t_.declared_loa_m or 100) * 0.6, to_stern_m=(t_.declared_loa_m or 100) * 0.4,
                to_port_m=(t_.declared_beam_m or 20) / 2, to_starboard_m=(t_.declared_beam_m or 20) / 2,
                destination=t_.dest_port,
            )
        )

    # --- routine basin traffic on the other lanes --------------------
    # Manifested, on their declared corridor centreline, no gaps: these
    # populate the basin picture and exercise multi-corridor matching, and
    # the pipeline should leave every one of them alone.
    basin_routes = {
        237704000: (list(CONSTANTA_BOSPHORUS_CENTRELINE), 0.0),
        240925000: (list(CONSTANTA_BOSPHORUS_CENTRELINE), 1.6),
        209884000: (list(reversed(CONSTANTA_BOSPHORUS_CENTRELINE)), 0.7),
        636092110: (list(BOSPHORUS_CAUCASUS_CENTRELINE), 0.0),
        372440000: (list(GEORGIA_BOSPHORUS_CENTRELINE), 0.4),
        271045500: (list(GEORGIA_BOSPHORUS_CENTRELINE), 2.3),
    }
    basin_transits = {t_.mmsi: t_ for t_ in transits}
    basin_rng = random.Random(seed + 4242)   # separate stream: keeps the
    # NW-shelf vignettes below byte-identical to the single-AOI scenario
    for mmsi, (route, start_h) in basin_routes.items():
        t_ = basin_transits[mmsi]
        speed = basin_rng.uniform(11.0, 13.0)
        positions += _route_fixes(
            mmsi, route, speed, BASE_T + start_h * 3600,
            seed=seed + mmsi % 991, end_t=NOW,
        )
        statics.append(
            AisStaticReport(
                mmsi=mmsi, t=BASE_T, imo=t_.imo, name=t_.vessel_name,
                ship_type=_ship_type_for(t_),
                to_bow_m=(t_.declared_loa_m or 100) * 0.6, to_stern_m=(t_.declared_loa_m or 100) * 0.4,
                to_port_m=(t_.declared_beam_m or 20) / 2, to_starboard_m=(t_.declared_beam_m or 20) / 2,
                destination=t_.dest_port,
            )
        )

    # --- the jamming cluster: ~14 non-manifested hulls degrading together --
    cluster_centre = LatLon(45.95, 30.85)
    jammed_example_mmsi = 273345001
    for i in range(14):
        m = 273345001 + i
        c = destination(cluster_centre, rng.uniform(0, 360), nm_to_m(rng.uniform(1, 9)))
        route = [c, destination(c, rng.uniform(180, 260), nm_to_m(22))]
        positions += _route_fixes(
            m, route, rng.uniform(6, 10), BASE_T,
            seed=seed + i, utc_second=62, position_accuracy=False,
            freeze_after=BASE_T + rng.uniform(1.0, 2.2) * 3600, end_t=NOW,
        )
        # Alternating trawlers and small coasters: what a 14-hull cluster on
        # the shelf actually looks like, and the smallest icons on the map.
        trawler = i % 2 == 0
        statics.append(AisStaticReport(
            mmsi=m, t=BASE_T, name=f"{'FV' if trawler else 'MV'} NEUTRAL {i+1}",
            ship_type=SHIP_TYPE_FISHING if trawler else SHIP_TYPE_CARGO,
            to_bow_m=15 if trawler else 52, to_stern_m=9 if trawler else 33,
            to_port_m=3.5 if trawler else 7, to_starboard_m=3.5 if trawler else 7))

    # --- the lone adversary: steals MV ANATOLIA's identity from a calm cell,
    #     with synthetic-track fingerprints. A second MMSI broadcasting the
    #     real ship's IMO/name 40 nm away is jamming-immune evidence.
    spoofer_mmsi = 271000999
    spoof_centre = LatLon(46.56, 31.33)   # calm cell, far from the real ANATOLIA
    positions += _frozen_spoof_fixes(spoofer_mmsi, spoof_centre, BASE_T + 2.0 * 3600, 200)
    statics.append(AisStaticReport(mmsi=spoofer_mmsi, t=BASE_T + 2 * 3600, imo=valid_imo(9300030),
                                   name="MV ANATOLIA", ship_type=SHIP_TYPE_CARGO,
                                   to_bow_m=70, to_stern_m=50,
                                   to_port_m=10, to_starboard_m=10))

    # --- shadow-fleet tanker: STS outside the anchorage + gap-then-reappear --
    stolen_cargo_mmsi = 352001999
    sts_a = stolen_cargo_mmsi
    sts_b = 352001777
    sts_pos = LatLon(46.31, 31.30)   # ~9 nm outside the Pivdennyi anchorage
    # earlier: a 44 h silence with a plausible round trip to Berdiansk
    pre_gap_start = BASE_T - 46 * 3600
    positions += _route_fixes(
        sts_a, [LatLon(46.24, 31.42), LatLon(46.20, 31.40)], 9.0, pre_gap_start,
        seed=seed + 11, dt_s=300.0,
        drop_windows=[(pre_gap_start + 1800, BASE_T - 2 * 3600)],
    )
    for m in (sts_a, sts_b):
        for i in range(90):
            jitter = 0.0016 * math.sin(i / 5.0) + 0.00025 * math.sin(i / 1.7)
            positions.append(
                AisPositionReport(
                    mmsi=m, t=BASE_T + 3.2 * 3600 + i * 60,
                    lat=sts_pos.lat + (0.0 if m == sts_a else 0.00035) + jitter * 0.4,
                    lon=sts_pos.lon + (0.0 if m == sts_a else 0.00025) + jitter * 0.3,
                    sog_kn=0.3, cog_deg=180.0, heading_deg=180.0, nav_status=1,
                    utc_second=7, position_accuracy=True, raim=True,
                    raw_ref=f"ais:{m}:{int(BASE_T + 3.2*3600 + i*60)}",
                )
            )
    statics.append(AisStaticReport(mmsi=sts_a, t=BASE_T, imo=valid_imo(9256020), name="MT KAPITAN VORONIN",
                                   ship_type=SHIP_TYPE_TANKER,
                                   to_bow_m=140, to_stern_m=110, to_port_m=16, to_starboard_m=16,
                                   destination="FOR ORDERS"))
    statics.append(AisStaticReport(mmsi=sts_b, t=BASE_T, imo=valid_imo(9256130), name="MT NEPTUN TRADER",
                                   ship_type=SHIP_TYPE_TANKER,
                                   to_bow_m=150, to_stern_m=110, to_port_m=17, to_starboard_m=17))

    feed = AisFeed(positions=positions, statics=statics)

    # --- track engine with real gap classification ----------------
    field = _interference_field()

    def coverage_fn(pos: LatLon, t: float) -> float:
        # NW Black Sea terrestrial coverage thins toward the SW end of the corridor
        _off_nm, _ = distance_to_polyline_m(pos, list(CORRIDOR_CENTRELINE))
        far_sw = pos.lat < 45.7
        return 0.7 if far_sw else 0.15

    def density_fn(pos: LatLon, t: float, mmsi: int) -> int:
        n = 0
        for series in feed.by_mmsi().values():
            for r in series:
                if abs(r.t - t) < 300 and m_to_nm(haversine_m(r.pos, pos)) < 30:
                    n += 1
                    break
        return n

    def manifest_silence_fn(mmsi: int, t: float, pos: LatLon) -> bool:
        return manifest.is_manifested(mmsi, t) and gf.corridors[0].deviation_nm(pos) < 6.0

    engine = TrackEngine(
        coverage_fn=coverage_fn,
        density_fn=density_fn,
        manifest_silence_fn=manifest_silence_fn,
    )
    tracks = engine.build(feed)

    # --- cameras ----------------------------------------------
    all_cameras = _cameras()
    cam_pivdennyi = all_cameras["CAM-PIVDENNYI-E"]
    cam_odesa = all_cameras["CAM-ODESA-S"]

    # --- the fast, low-freeboard night contact (Priority 1) -------
    anchored = ProtectedAsset(
        asset_id="ANCHORED-KATERYNA", kind="anchored_merchant",
        pos=LatLon(46.4700, 31.1900), crew=21, laden=True, name="MV KATERYNA at anchor",
    )
    fast_start = LatLon(46.5448, 31.3597)
    fast_now = destination(fast_start, 235.0, nm_to_m(3.0))
    fast_sog, fast_cog = 34.0, initial_bearing_deg(fast_now, anchored.pos)
    eo_dets = []
    for k in range(6):
        tk = NOW - (5 - k) * 8
        p = destination(fast_now, fast_cog, nm_to_m(fast_sog * 0.514444 * (k - 5) * 8 / 1852.0 * -1))
        # column from bearing:
        brg = initial_bearing_deg(cam_pivdennyi.pos, p)
        rel = ((brg - cam_pivdennyi.bearing_deg + 540) % 360) - 180
        u = cam_pivdennyi.c_x_px + math.tan(math.radians(rel)) * cam_pivdennyi.f_x_px
        eo_dets.append(
            EoDetection(
                detection_id=f"eo-fast-{k}", camera_id=cam_pivdennyi.camera_id, t=tk,
                u_px=u, v_px=cam_pivdennyi.c_y_px + 120, width_px=9, height_px=5,
                score=0.71, klass="wake", wake_len_px=40.0, visibility=0.45,
            )
        )
    fast_eo_track = EoTrack("eot-fast-01", cam_pivdennyi.camera_id, eo_dets)

    contacts: list[Contact] = []
    for mmsi, tr in tracks.items():
        mm = manifest.match(mmsi=mmsi, at=NOW)
        lp = tr.point_at(NOW) or tr.last_point
        contacts.append(
            Contact(
                contact_id=f"AIS-{mmsi}",
                kind=ContactKind.AIS_ONLY,
                last_t=lp.t,
                last_pos=lp.pos,
                last_sog_kn=lp.derived_sog_kn,
                last_cog_deg=lp.derived_cog_deg,
                mmsi=mmsi,
                imo=tr.static.imo if tr.static else None,
                name=tr.static.name if tr.static else None,
                observed_loa_m=None,
                track=tr,
                manifest=mm,
                associated_ais=(mm is not None),
                night=True,
            )
        )

    # attach the spoofer's observed hull size (from CAM-ODESA-S) so the
    # dimension-mismatch test has something to bite on
    for c in contacts:
        if c.mmsi == spoofer_mmsi:
            c.observed_loa_m = 250.0
            c.notes.append("observed hull ~250 m vs declared LOA 120 m (MV ANATOLIA)")

    fast_contact = Contact(
        contact_id="EO-FAST-01",
        kind=ContactKind.EO_ONLY,
        last_t=NOW,
        last_pos=fast_now,
        last_sog_kn=fast_sog,
        last_cog_deg=fast_cog,
        observed_loa_m=8.0,
        eo_tracks=[(cam_pivdennyi, fast_eo_track)],
        night=True,
    )
    contacts.append(fast_contact)

    # a drifting object near the NAVTEX box (hazard, not threat)
    drift_pos = LatLon(45.83, 30.60)
    drift_pred = env.predicted_drift(drift_pos, NOW)
    contacts.append(
        Contact(
            contact_id="EO-DRIFT-01",
            kind=ContactKind.EO_ONLY,
            last_t=NOW,
            last_pos=drift_pos,
            last_sog_kn=round(drift_pred.rate_kn, 2),
            last_cog_deg=round(drift_pred.set_deg, 1),
            observed_loa_m=1.4,
            eo_tracks=[(cam_odesa, EoTrack("eot-drift", cam_odesa.camera_id, [
                EoDetection("eo-drift-0", cam_odesa.camera_id, NOW - 300, cam_odesa.c_x_px + 40,
                            cam_odesa.c_y_px + 30, 4, 3, 0.4, klass="debris", visibility=0.6),
                EoDetection("eo-drift-1", cam_odesa.camera_id, NOW, cam_odesa.c_x_px + 41,
                            cam_odesa.c_y_px + 30, 4, 3, 0.4, klass="debris", visibility=0.6),
            ]))],
            night=True,
        )
    )

    scene = Scene(
        now=NOW,
        aoi_name="Black Sea",
        tracks=tracks,
        contacts=contacts,
        manifest=manifest,
        geofences=gf,
        interference=field,
        environment=env,
        cameras=all_cameras,
        protected_assets=[anchored],
        ports=BASIN_PORTS,
        occupied_ports=OCCUPIED_PORTS,
    )

    return ScenarioBundle(
        scene=scene,
        feed=feed,
        spoofer_mmsi=spoofer_mmsi,
        jammed_example_mmsi=jammed_example_mmsi,
        fast_contact_id="EO-FAST-01",
        sts_pair=(f"AIS-{sts_a}", f"AIS-{sts_b}"),
        stolen_cargo_mmsi=stolen_cargo_mmsi,
    )


# --------------------------------------------------------------------------
# forensic-mode history
# --------------------------------------------------------------------------

def historical_incident(seed: int = 7) -> tuple[Scene, Incident, list[Sentinel1Pass]]:
    """A past strike on a bulk carrier in open water off Odesa (Section 8)."""

    bundle = build_watch_scene(seed)
    scene = bundle.scene

    t_incident = BASE_T + 2.5 * 3600
    victim_mmsi = 636029001
    victim_route = [LatLon(46.2102, 30.7805), LatLon(46.0126, 30.6079), LatLon(45.9135, 30.4931)]
    victim_fixes = _route_fixes(victim_mmsi, victim_route, 11.5, BASE_T + 0.5 * 3600,
                                seed=seed + 5,
                                drop_windows=[(t_incident + 120, BASE_T + WINDOW_S)])
    feed = AisFeed(positions=list(bundle.feed.positions) + victim_fixes,
                   statics=list(bundle.feed.statics) + [
                       AisStaticReport(mmsi=victim_mmsi, t=BASE_T, imo=valid_imo(9401230),
                                       name="MV GOLDEN LEO", ship_type=SHIP_TYPE_CARGO,
                                       to_bow_m=120, to_stern_m=110,
                                       to_port_m=16, to_starboard_m=16, destination="Constanta")])
    engine = TrackEngine()
    scene.tracks = engine.build(feed)

    # a non-cooperative contact an hour before, within 6 nm of the incident,
    # held on a coastal thermal camera (bearing-only)
    approach = destination(LatLon(45.9135, 30.4931), 60.0, nm_to_m(5.0))
    cam = scene.cameras["CAM-ODESA-S"]
    pre_dets = []
    for j in range(4):
        tj = t_incident - 900 - (3 - j) * 20
        pj = destination(approach, 60.0, nm_to_m(28.0 * 0.514444 * (j - 3) * 20 / 1852.0))
        brg = initial_bearing_deg(cam.pos, pj)
        rel = ((brg - cam.bearing_deg + 540) % 360) - 180
        u = cam.c_x_px + math.tan(math.radians(rel)) * cam.f_x_px
        pre_dets.append(
            EoDetection(f"eo-prestrike-{j}", cam.camera_id, tj, u, cam.c_y_px + 90,
                        8, 5, 0.66, klass="wake", wake_len_px=32.0, visibility=0.5)
        )
    scene.contacts = list(scene.contacts) + [
        Contact(
            contact_id="EO-PRESTRIKE-01",
            kind=ContactKind.EO_ONLY,
            last_t=t_incident - 900,
            last_pos=approach,
            last_sog_kn=28.0,
            last_cog_deg=initial_bearing_deg(approach, LatLon(45.9135, 30.4931)),
            observed_loa_m=7.0,
            eo_tracks=[(cam, EoTrack("eot-prestrike", cam.camera_id, pre_dets))],
            night=True,
        )
    ]

    incident = Incident(
        incident_id="INC-2026-0719-ODS",
        kind=IncidentType.STRIKE,
        t=t_incident,
        pos=LatLon(45.9135, 30.4931),
        victim_mmsi=victim_mmsi,
        victim_name="MV GOLDEN LEO",
        narrative="Bulk carrier struck in open water ~ 40 nm SSE of Odesa; flooding, abandoned, subsequently sank.",
    )
    s1 = [
        Sentinel1Pass("S1A_IW_GRDH_2026_0719_0312", t_incident - 40 * 60, 7,
                      "ascending, covers the incident box and the corridor SW leg"),
        Sentinel1Pass("S1A_IW_GRDH_2026_0719_0841", t_incident + 5.1 * 3600, 80,
                      "descending, post-incident, covers drift area"),
    ]
    return scene, incident, s1


# --------------------------------------------------------------------------
# live and archived scenes
# --------------------------------------------------------------------------
#
# Same Scene shape as the seeded scenario, assembled from the connectors in
# maritime_sa.sources. Every layer is fetched independently and every failure
# is recorded rather than raised, because a partial real picture is useful
# and a silently-empty one is dangerous (build plan Section 10, "absence of
# evidence"). What did and did not arrive comes back on the bundle's
# ``provenance``.

_CELL = 0.25          # degrees; matches InterferenceField's native cell size
_SOLAR_NIGHT_DEG = -6.0   # civil twilight: below this, EO needs thermal


def _solar_elevation_deg(lat: float, lon: float, t: float) -> float:
    """Solar elevation angle, NOAA low-precision algorithm.

    Good to a fraction of a degree, which is far more than enough to decide
    the ``night`` flag that drives EO visibility and the night-approach
    consequence terms. The seeded scenario hard-codes ``night=True``; a real
    scene has to work it out from the window's actual timestamp.
    """

    day = t / 86400.0 - 10957.5            # days from J2000.0
    mean_long = (280.460 + 0.9856474 * day) % 360.0
    mean_anom = math.radians((357.528 + 0.9856003 * day) % 360.0)
    ecl_long = math.radians(
        mean_long + 1.915 * math.sin(mean_anom) + 0.020 * math.sin(2 * mean_anom)
    )
    obliquity = math.radians(23.439 - 0.0000004 * day)
    decl = math.asin(math.sin(obliquity) * math.sin(ecl_long))
    # Greenwich hour angle of the sun, via GMST
    gmst = (18.697374558 + 24.06570982441908 * day) % 24.0
    ra = math.atan2(math.cos(obliquity) * math.sin(ecl_long), math.cos(ecl_long))
    hour_angle = math.radians((gmst * 15.0 + lon - math.degrees(ra) + 540.0) % 360.0 - 180.0)
    phi = math.radians(lat)
    sin_elev = math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(hour_angle)
    return math.degrees(math.asin(max(-1.0, min(1.0, sin_elev))))


def _is_night(bbox: tuple[float, float, float, float], t: float) -> bool:
    lat = 0.5 * (bbox[0] + bbox[2])
    lon = 0.5 * (bbox[1] + bbox[3])
    return _solar_elevation_deg(lat, lon, t) < _SOLAR_NIGHT_DEG


def _cell_key(lat: float, lon: float) -> tuple[int, int]:
    return int(math.floor(lat / _CELL)), int(math.floor(lon / _CELL))


def _ais_interference_contributions(feed: AisFeed, field: InterferenceField) -> int:
    """Fold the AIS-self-report and behavioural terms of I(x, t) out of the feed.

    Tech doc, "The ambient field", contributions 2 and 3:

    * *AIS self-reported* -- the rate of UTC-second >= 60 and low
      position-accuracy among **all** receptions in the cell. This is the
      transponders' own confession of GNSS trouble, aggregated.
    * *Behavioural* -- the fraction of tracks in the cell reporting a frozen
      position while their timestamp advances.

    The seeded scenario hand-authors these; here they are measured off the
    real feed, which is the whole point of running against live data. Both
    are computed per 0.25 deg cell per 15-minute step, so they land in the
    same raster the ADS-B contribution does.

    Note the asymmetry that makes this safe: these two contributions are
    derived from AIS, the channel an adversary *can* forge, which is exactly
    why they are weighted below ADS-B in ``interference._W``. A coordinated
    spoof can push these; it cannot push overflying aircraft.
    """

    from .interference import STEP_S

    # (cell, step) -> receptions, confessions, and per-MMSI frozen state
    receptions: dict[tuple[int, int, int], int] = {}
    confessions: dict[tuple[int, int, int], int] = {}
    hulls: dict[tuple[int, int, int], set[int]] = {}
    frozen_hulls: dict[tuple[int, int, int], set[int]] = {}

    last_fix: dict[int, tuple[float, float, float]] = {}   # mmsi -> (lat, lon, t)

    for r in sorted(feed.positions, key=lambda x: x.t):
        ci, cj = _cell_key(r.lat, r.lon)
        ck = int(math.floor(r.t / STEP_S))
        key = (ci, cj, ck)

        receptions[key] = receptions.get(key, 0) + 1
        if confesses_gnss_trouble(r.utc_second, r.position_accuracy):
            confessions[key] = confessions.get(key, 0) + 1

        hulls.setdefault(key, set()).add(r.mmsi)
        prev = last_fix.get(r.mmsi)
        if prev is not None:
            plat, plon, pt = prev
            # identical position with the clock advancing past one report
            # interval: a frozen fix, the classic denial signature
            if r.t - pt > 60.0 and plat == r.lat and plon == r.lon:
                frozen_hulls.setdefault(key, set()).add(r.mmsi)
        last_fix[r.mmsi] = (r.lat, r.lon, r.t)

    written = 0
    for key, n in receptions.items():
        ci, cj, ck = key
        lat = (ci + 0.5) * _CELL
        lon = (cj + 0.5) * _CELL
        t = ck * STEP_S
        field.add_ais_selfreport(lat, lon, t, frac_utc_ge60=confessions.get(key, 0) / n, n=n)
        n_hulls = len(hulls.get(key, ()))
        if n_hulls:
            field.add_behavioural(lat, lon, t, frac_frozen=len(frozen_hulls.get(key, ())) / n_hulls)
        written += 1
    return written


def _coverage_from_feed(feed: AisFeed) -> CoverageFn:
    """A coverage function measured from where receptions actually landed.

    The seeded scenario uses a hand-drawn heuristic ("coverage thins toward
    the SW end of the corridor"). With a real feed we can do better: a cell
    the receiver network never hears anything in *is* a poor-coverage cell,
    and the gap classifier should exculpate silence there. Returns the
    probability that coverage is poor, which is what ``TrackEngine`` expects.
    """

    counts: dict[tuple[int, int], int] = {}
    for r in feed.positions:
        key = _cell_key(r.lat, r.lon)
        counts[key] = counts.get(key, 0) + 1
    busiest = max(counts.values(), default=0)

    def coverage_fn(pos: LatLon, t: float) -> float:
        if busiest == 0:
            # heard nothing at all: every gap is a coverage gap, not a signal
            return 1.0
        # take the ring's best, so one quiet cell beside a busy one is not
        # scored as poor coverage
        ci, cj = _cell_key(pos.lat, pos.lon)
        here = max(
            counts.get((ci + di, cj + dj), 0)
            for di in (-1, 0, 1)
            for dj in (-1, 0, 1)
        )
        return max(0.0, min(1.0, 1.0 - (here / (0.25 * busiest))))

    return coverage_fn


def _density_from_feed(feed: AisFeed) -> DensityFn:
    """Nearby-track count for the slot-collision test, binned for speed.

    The seeded scenario's version is a nested scan over every report, which
    is fine for 30 hulls and quadratic death on a real basin-wide feed.
    """

    from .interference import STEP_S

    bins: dict[tuple[int, int, int], set[int]] = {}
    for r in feed.positions:
        ci, cj = _cell_key(r.lat, r.lon)
        ck = int(math.floor(r.t / STEP_S))
        bins.setdefault((ci, cj, ck), set()).add(r.mmsi)

    def density_fn(pos: LatLon, t: float, mmsi: int) -> int:
        ci, cj = _cell_key(pos.lat, pos.lon)
        ck = int(math.floor(t / STEP_S))
        near: set[int] = set()
        for di in (-1, 0, 1):          # ~0.75 deg box ~= 40 nm, matching the
            for dj in (-1, 0, 1):      # radius the gap classifier reasons over
                for dk in (-1, 0, 1):
                    near |= bins.get((ci + di, cj + dj, ck + dk), set())
        near.discard(mmsi)
        return len(near)

    return density_fn


def _contacts_from_tracks(
    tracks: dict[int, Track], manifest: Manifest, now: float, night: bool
) -> list[Contact]:
    """One AIS contact per track, joined to the manifest where one exists."""

    contacts: list[Contact] = []
    for mmsi, tr in tracks.items():
        lp = tr.point_at(now) or tr.last_point
        mm = manifest.match(mmsi=mmsi, at=now)
        contacts.append(
            Contact(
                contact_id=f"AIS-{mmsi}",
                kind=ContactKind.AIS_ONLY,
                last_t=lp.t,
                last_pos=lp.pos,
                last_sog_kn=lp.derived_sog_kn,
                last_cog_deg=lp.derived_cog_deg,
                mmsi=mmsi,
                imo=tr.static.imo if tr.static else None,
                name=tr.static.name if tr.static else None,
                observed_loa_m=None,        # needs EO or SAR; unavailable live
                track=tr,
                manifest=mm,
                associated_ais=(mm is not None),
                night=night,
            )
        )
    return contacts


def _attach_derived_events(contacts: list[Contact], events: list["DerivedEvent"]) -> int:
    """Hang GFW events on the contacts they describe, as notes only.

    Corroboration, never score: these came out of somebody else's model, and
    the ledger only accumulates terms this system can defend line by line.
    """

    by_mmsi: dict[int, Contact] = {c.mmsi: c for c in contacts if c.mmsi is not None}
    attached = 0
    for ev in events:
        for mmsi in (ev.mmsi, ev.counterpart_mmsi):
            contact = by_mmsi.get(mmsi) if mmsi is not None else None
            if contact is not None:
                contact.notes.append(ev.note())
                attached += 1
    return attached


def build_real_scene(
    window: "Window",
    *,
    manifest_path: str | None = None,
    aoi_name: str = "Black Sea",
) -> ScenarioBundle:
    """Assemble a Scene from real sources over ``window``.

    Picks each layer's live or archive connector from ``window.is_live``, so
    the same call serves "the last 20 minutes" and "six hours on 14 March".
    Layers that cannot be fetched are recorded in the returned bundle's
    ``provenance`` and left empty -- never substituted with synthetic data,
    which would make a real scene quietly indistinguishable from the demo.
    """

    from .sources import (adsb, ais_store, aisstream, gfw, gpsjam, manifest_file,
                          navtex, openmeteo)
    from .sources.base import Provenance, SourceUnavailable

    prov = Provenance(window=window)
    now = window.t1

    # --- AIS: live stream, or replay of what we recorded before -----
    feed = AisFeed()
    try:
        if window.is_live:
            feed, report = aisstream.fetch(window)
            prov.add(report)
            if feed.positions:
                # today's stream is tomorrow's archive -- unless the store is
                # mounted read-only, which is the container's normal state.
                # That is a failed *store*, not a failed AIS layer: the feed
                # was heard and the scene still uses it, so say so precisely
                # rather than degrading a layer that actually worked.
                try:
                    n = ais_store.record(feed, source="aisstream")
                    prov.add(SourceReport("ais_store", "ais", "live", True,
                                          f"recorded {n} rows for later replay",
                                          n, str(ais_store.store_dir())))
                except OSError as exc:
                    prov.add(SourceReport("ais_store", "ais", "live", False,
                                          f"not recorded (store not writable): {exc.strerror or exc}",
                                          0, str(ais_store.store_dir())))
        else:
            feed, report = ais_store.fetch(window)
            prov.add(report)
    except SourceUnavailable as exc:
        prov.unavailable(exc.source, "ais", exc.reason)

    # --- ambient GNSS interference ---------------------------------
    field = InterferenceField()
    try:
        if window.is_live:
            field, report = adsb.fetch(window, field)
        else:
            field, report = gpsjam.fetch(window, field)
        prov.add(report)
    except SourceUnavailable as exc:
        prov.unavailable(exc.source, "interference", exc.reason)

    # the AIS-derived halves of the field, measured off the feed we just got
    if feed.positions:
        n_cells = _ais_interference_contributions(feed, field)
        prov.add(SourceReport("ais_derived", "interference", window.mode, n_cells > 0,
                              f"self-report + behavioural terms over {n_cells} cell-steps",
                              n_cells, "computed from the AIS feed"))

    # --- currents and wind ----------------------------------------
    env = EnvironmentField()
    try:
        env, report = openmeteo.fetch(window)
        prov.add(report)
    except SourceUnavailable as exc:
        prov.unavailable(exc.source, "environment", exc.reason)

    # --- declared transit manifest (operator-supplied only) ---------
    manifest = Manifest()
    try:
        manifest, report = manifest_file.fetch(window, manifest_path)
        prov.add(report)
    except SourceUnavailable as exc:
        prov.unavailable(exc.source, "manifest", exc.reason)

    # --- AIS-derived events, as corroboration ----------------------
    events: list[DerivedEvent] = []
    try:
        events, report = gfw.fetch(window)
        prov.add(report)
    except SourceUnavailable as exc:
        prov.unavailable(exc.source, "derived_events", exc.reason)

    # --- EO: no public feed exists for these sites ------------------
    prov.unavailable(
        "eo", "eo",
        "no public feed for the coastal EO/thermal sites; simulated in the seeded "
        "scenario only (build plan Section 9)",
    )

    # --- tracks, with coverage and density measured from the feed ---
    gf = _geofences()

    # --- NAVTEX: live warnings replace the hand-placed hazard boxes ---
    # The seeded geofences carry an illustrative mine box; when the broadcast
    # feed answers, its zones are authoritative for the hazard layer, so the
    # placeholders are dropped rather than drawn alongside real ones.
    try:
        nav, report = navtex.fetch(window)
        prov.add(report)
        if nav.zones:
            placeholder = {ZoneKind.MINE_DANGER, ZoneKind.NAVTEX_WARNING}
            gf.zones = [z for z in gf.zones if z.kind not in placeholder]
            gf.zones.extend(nav.zones)
    except SourceUnavailable as exc:
        prov.unavailable(exc.source, "navtex", exc.reason)

    def manifest_silence_fn(mmsi: int, t: float, pos: LatLon) -> bool:
        return manifest.is_manifested(mmsi, t) and gf.corridors[0].deviation_nm(pos) < 6.0

    engine = TrackEngine(
        coverage_fn=_coverage_from_feed(feed),
        density_fn=_density_from_feed(feed),
        manifest_silence_fn=manifest_silence_fn,
    )
    tracks = engine.build(feed)

    night = _is_night(window.bbox, now)
    contacts = _contacts_from_tracks(tracks, manifest, now, night)
    n_attached = _attach_derived_events(contacts, events)
    if events:
        prov.add(SourceReport("gfw", "derived_events", "archive", True,
                              f"{n_attached} event notes attached to contacts",
                              n_attached, "join on MMSI"))

    scene = Scene(
        now=now,
        aoi_name=aoi_name,
        tracks=tracks,
        contacts=contacts,
        manifest=manifest,
        geofences=gf,
        interference=field,
        environment=env,
        cameras=_cameras(),          # real sites, no detections wired
        protected_assets=[],         # needs the manifest / port-state layer
        ports=BASIN_PORTS,
        occupied_ports=OCCUPIED_PORTS,
    )
    return ScenarioBundle(scene=scene, feed=feed, provenance=prov, derived_events=events)


def build_live_scene(
    *, listen_s: float = 120.0, manifest_path: str | None = None
) -> ScenarioBundle:
    """A scene from feeds running right now.

    ``listen_s`` is how long the AIS WebSocket is held open; the other
    layers are point queries and return immediately. Two minutes is enough
    to hear the basin's steady traffic without stalling a demo, but a
    thin-coverage window may legitimately produce very few tracks -- the
    build plan is explicit that Black Sea AIS gaps are normal, not signal.
    """

    from .sources.base import Window

    t1 = time.time()
    return build_real_scene(Window(t1 - listen_s, t1), manifest_path=manifest_path)


def build_archive_scene(
    at: float | str,
    *,
    window_s: float = WINDOW_S,
    manifest_path: str | None = None,
) -> ScenarioBundle:
    """A scene from archived data for a window ending at ``at``.

    ``at`` is epoch seconds or an ISO-8601 timestamp. This is the mode
    retro-validation and forensic replay want: pick the hour an incident
    happened and rebuild what the watch picture looked like then.
    """

    from .sources.base import Window

    if isinstance(at, str):
        text = at.replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        t1 = dt.timestamp()
    else:
        t1 = float(at)
    # replay=True: naming an instant means "show me what was recorded then",
    # even if it is inside the live horizon. Otherwise scrubbing back an hour
    # would re-open the live stream and label now as then.
    return build_real_scene(Window(t1 - window_s, t1, replay=True), manifest_path=manifest_path)
