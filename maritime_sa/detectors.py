"""Threat-behaviour detectors for the Black Sea AOI (build plan Section 4D).

Ordered by how much they matter, tuned to the NW shelf off Odesa where the
scored traffic is:

1. small, fast, low-freeboard contact closing on a port or an anchored
   merchant -- detect the wake, not the hull; minutes matter, so this
   dominates the queue whenever it fires;
2. manifested merchant deviating from the declared corridor, especially
   toward a mine danger area or a NAVTEX-warned box;
3. drifting object with no propulsion signature -- hazard warning, not a
   threat alert;
4. pre-attack loitering / repeat survey near approaches, anchorages, platforms;
5. ship-to-ship transfer outside a designated anchorage;
6. gap-then-reappear at an occupied port (stolen-cargo pattern).

Every detector returns :class:`Indicator` s carrying ledger terms and a
recommended *protective* action. No detector asserts intent (Section 11).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .contacts import Contact, ProtectedAsset
from .geodesy import (
    LatLon,
    angular_diff_deg,
    haversine_m,
    initial_bearing_deg,
    m_to_nm,
    nm_to_m,
)
from .geofence import GeofenceSet, ZoneKind
from .ledger import LedgerTerm, TermKind
from .weights import db as W, scale as W_scale
from .scene import Scene


class ActionClass(str, Enum):
    """Cheapest-sufficient protective actions, ascending cost (Section 4E)."""

    NONE = "none"
    WARN_MASTER = "warn_master"
    HOLD_DEPARTURE = "hold_departure"
    REROUTE_IN_CORRIDOR = "reroute_in_corridor"
    HAZARD_BROADCAST = "hazard_broadcast"
    REQUEST_AIR_DEFENCE = "request_air_defence"
    TASK_ESCORT = "task_escort"
    TASK_PATROL = "task_patrol"
    GENERATE_DOSSIER = "generate_dossier"
    ABSTAIN = "abstain"           # insufficient evidence, defer to watch officer


ACTION_COST = {
    ActionClass.NONE: 0.0,
    ActionClass.ABSTAIN: 0.1,
    ActionClass.WARN_MASTER: 1.0,
    ActionClass.HAZARD_BROADCAST: 1.0,
    ActionClass.HOLD_DEPARTURE: 2.0,
    ActionClass.REROUTE_IN_CORRIDOR: 3.0,
    ActionClass.GENERATE_DOSSIER: 2.0,
    ActionClass.REQUEST_AIR_DEFENCE: 6.0,
    ActionClass.TASK_ESCORT: 7.0,
    ActionClass.TASK_PATROL: 8.0,
}

# Rough lead time (seconds) before an action takes effect -- feeds the
# deadline-scheduling feasibility gate.
ACTION_LEAD_S = {
    ActionClass.WARN_MASTER: 120,
    ActionClass.HOLD_DEPARTURE: 300,
    ActionClass.REROUTE_IN_CORRIDOR: 600,
    ActionClass.HAZARD_BROADCAST: 120,
    ActionClass.REQUEST_AIR_DEFENCE: 240,
    ActionClass.TASK_ESCORT: 1800,
    ActionClass.TASK_PATROL: 2400,
    ActionClass.GENERATE_DOSSIER: 0,
    ActionClass.ABSTAIN: 0,
    ActionClass.NONE: 0,
}


@dataclass(slots=True)
class Indicator:
    kind: str
    contact_id: str
    t: float
    summary: str
    terms: list[LedgerTerm] = field(default_factory=list)
    recommended_action: ActionClass = ActionClass.NONE
    deadline_t: float | None = None            # time-to-irreversibility
    consequence_class: str = "unknown"         # people+hulls language, Section 4E
    exposed: list[str] = field(default_factory=list)
    hazard_only: bool = False                  # feeds a hazard warning, not a threat alert
    visibility: float = 1.0
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "contact_id": self.contact_id,
            "t": self.t,
            "summary": self.summary,
            "recommended_action": self.recommended_action.value,
            "deadline_t": self.deadline_t,
            "seconds_to_deadline": None if self.deadline_t is None else round(self.deadline_t - self.t, 1),
            "consequence_class": self.consequence_class,
            "exposed": self.exposed,
            "hazard_only": self.hazard_only,
            "visibility": round(self.visibility, 2),
            "terms": [term.to_dict() for term in self.terms],
            "provenance": self.provenance,
        }


# --------------------------------------------------------------------------
# 1. Fast unassociated contact closing on a protected asset
# --------------------------------------------------------------------------

def detect_unassociated_fast_contact(
    scene: Scene,
    *,
    closing_speed_kn: float = 18.0,
    max_range_nm: float = 12.0,
) -> list[Indicator]:
    out: list[Indicator] = []
    for c in scene.contacts:
        if c.is_cooperative:
            continue
        if c.last_pos is None or c.last_sog_kn is None or c.last_cog_deg is None:
            continue
        # nearest protected asset and the geometry of the approach
        best: tuple[ProtectedAsset, float, float] | None = None
        for a in scene.protected_assets:
            rng_nm = m_to_nm(haversine_m(c.last_pos, a.pos))
            if rng_nm > max_range_nm:
                continue
            brg_to_asset = initial_bearing_deg(c.last_pos, a.pos)
            off_axis = abs(angular_diff_deg(c.last_cog_deg, brg_to_asset))
            closing = c.last_sog_kn * max(0.0, (90.0 - off_axis) / 90.0)
            if closing < 1.0:
                continue
            tta_s = nm_to_m(rng_nm) / max(closing * 0.514444, 0.1)
            if best is None or tta_s < best[2]:
                best = (a, rng_nm, tta_s)
        if best is None:
            continue
        asset, rng_nm, tta_s = best
        eo = c.eo_tracks[0][1] if c.eo_tracks else None
        wake = bool(eo and eo.has_wake_signature())
        fast = (c.last_sog_kn >= closing_speed_kn) or wake
        if not fast:
            continue

        terms = [
            LedgerTerm(
                "no AIS, no manifest entry, closing on a protected asset",
                W("FAST_CONTACT_UNCOOPERATIVE_CLOSING"),
                TermKind.INCRIMINATING,
                {"range_nm": round(rng_nm, 2), "closing_sog_kn": round(c.last_sog_kn, 1)},
                key="FAST_CONTACT_UNCOOPERATIVE_CLOSING",
            )
        ]
        if wake:
            terms.append(
                LedgerTerm(
                    "wake signature large relative to hull (low-freeboard fast craft)",
                    W("WAKE_SIGNATURE_LOW_FREEBOARD"),
                    TermKind.INCRIMINATING,
                    {"eo_track": eo.track_id if eo else None},
                    key="WAKE_SIGNATURE_LOW_FREEBOARD",
                )
            )
        if c.night:
            terms.append(LedgerTerm("night approach", W("NIGHT_APPROACH"), TermKind.INCRIMINATING, {},
                                    key="NIGHT_APPROACH"))
        if c.visibility < 0.5:
            terms.append(
                LedgerTerm(
                    f"degraded sensor visibility ({c.visibility:.2f}) -- confidence capped, not cleared",
                    0.0,
                    TermKind.OBSERVATION,
                    {},
                    key="SENSOR_VISIBILITY_DEGRADED",
                )
            )
        consequence = "loaded merchant with crew alongside a berth" if asset.laden and asset.crew else asset.kind
        out.append(
            Indicator(
                kind="fast_unassociated_contact",
                contact_id=c.contact_id,
                t=scene.now,
                summary=(
                    f"Unidentified {'wake ' if wake else ''}contact {rng_nm:.1f} nm from {asset.name or asset.asset_id}, "
                    f"~{tta_s / 60:.0f} min to CPA at {c.last_sog_kn:.0f} kn"
                ),
                terms=terms,
                recommended_action=ActionClass.REQUEST_AIR_DEFENCE,
                deadline_t=scene.now + tta_s,
                consequence_class=consequence,
                exposed=[asset.asset_id],
                visibility=c.visibility,
                provenance={"asset": asset.to_dict(), "tta_s": round(tta_s, 1), "wake": wake},
            )
        )
    return out


# --------------------------------------------------------------------------
# 2. Manifested merchant deviating from the declared corridor
# --------------------------------------------------------------------------

def detect_corridor_deviation(
    scene: Scene,
    *,
    deviation_nm: float = 2.0,
) -> list[Indicator]:
    out: list[Indicator] = []
    for c in scene.contacts:
        if not c.is_manifested or c.last_pos is None:
            continue
        corridor_id = c.manifest.transit.corridor_id if c.manifest else None
        corr = scene.geofences.corridor(corridor_id) if corridor_id else None
        if corr is None and scene.geofences.corridors:
            corr = scene.geofences.corridors[0]
        if corr is None:
            continue
        dev = corr.deviation_nm(c.last_pos)
        if dev < deviation_nm:
            continue

        terms = [
            LedgerTerm(
                f"manifested transit {dev:.1f} nm outside the declared corridor buffer",
                min(
                    W_scale("CORRIDOR_DEVIATION", "cap"),
                    W_scale("CORRIDOR_DEVIATION", "base") + W_scale("CORRIDOR_DEVIATION", "per_nm") * dev,
                ),
                TermKind.INCRIMINATING,
                {"deviation_nm": round(dev, 2), "corridor_id": corr.corridor_id},
                key="CORRIDOR_DEVIATION",
            )
        ]
        action = ActionClass.WARN_MASTER
        exposed: list[str] = []
        toward_hazard = False
        for kind in (ZoneKind.MINE_DANGER, ZoneKind.NAVTEX_WARNING):
            hit = scene.geofences.nearest_zone(c.last_pos, kind)
            if hit is None:
                continue
            zone, zrng = hit
            heading_at_zone = _heading_towards(c, zone_centroid(zone.polygon))
            if zrng < 5.0 and heading_at_zone:
                toward_hazard = True
                exposed.append(zone.zone_id)
                terms.append(
                    LedgerTerm(
                        f"heading toward {zone.kind.value} zone {zone.name or zone.zone_id} ({zrng:.1f} nm)",
                        W("HEADING_TOWARD_HAZARD_ZONE"),
                        TermKind.INCRIMINATING,
                        {"zone": zone.to_dict(), "range_nm": round(zrng, 2)},
                        key="HEADING_TOWARD_HAZARD_ZONE",
                    )
                )
        # crew/laden -> consequence class
        laden = bool(c.manifest and c.manifest.transit.laden)
        crew = (c.manifest.transit.crew if c.manifest else None) or 0
        consequence = "crew at risk near a mine danger area" if toward_hazard else "single manifested hull off route"
        deadline = None
        if toward_hazard:
            # crude time to reach the zone edge
            spd = max(c.last_sog_kn or 6.0, 1.0)
            zrng = min(
                (scene.geofences.nearest_zone(c.last_pos, k)[1]
                 for k in (ZoneKind.MINE_DANGER, ZoneKind.NAVTEX_WARNING)
                 if scene.geofences.nearest_zone(c.last_pos, k)),
                default=5.0,
            )
            deadline = scene.now + nm_to_m(zrng) / (spd * 0.514444)

        out.append(
            Indicator(
                kind="corridor_deviation",
                contact_id=c.contact_id,
                t=scene.now,
                summary=(
                    f"{c.name or c.manifest.transit.vessel_name} is {dev:.1f} nm off the declared corridor"
                    + (" and standing into a hazard zone" if toward_hazard else "")
                ),
                terms=terms,
                recommended_action=ActionClass.REROUTE_IN_CORRIDOR if toward_hazard else action,
                deadline_t=deadline,
                consequence_class=consequence,
                exposed=exposed,
                provenance={"deviation_nm": round(dev, 2), "laden": laden, "crew": crew},
            )
        )
    return out


# --------------------------------------------------------------------------
# 3. Drifting object with no propulsion signature (hazard, not threat)
# --------------------------------------------------------------------------

def detect_drifting_object(scene: Scene) -> list[Indicator]:
    out: list[Indicator] = []
    for c in scene.contacts:
        if c.mmsi is not None or c.is_cooperative:
            continue
        if c.last_pos is None or c.last_sog_kn is None or c.last_cog_deg is None:
            continue
        if c.last_sog_kn > 3.0:
            continue
        eo = c.eo_tracks[0][1] if c.eo_tracks else None
        if eo and eo.has_wake_signature():
            continue
        if c.observed_loa_m is not None and c.observed_loa_m > 20.0:
            continue
        if not scene.environment.is_consistent_with_drift(
            c.last_pos, scene.now, c.last_sog_kn, c.last_cog_deg
        ):
            continue
        pred = scene.environment.predicted_drift(c.last_pos, scene.now)
        terms = [
            LedgerTerm(
                "velocity matches local current+wind, no wake, small cross-section, no AIS",
                0.0,
                TermKind.OBSERVATION,
                {
                    "observed_sog_kn": round(c.last_sog_kn, 2),
                    "predicted_drift_kn": round(pred.rate_kn, 2),
                    "predicted_set_deg": round(pred.set_deg, 1),
                },
                key="DRIFT_MATCHES_ENVIRONMENT",
            )
        ]
        out.append(
            Indicator(
                kind="drifting_object",
                contact_id=c.contact_id,
                t=scene.now,
                summary=f"Unpowered drifting object, set {pred.set_deg:.0f}deg at {pred.rate_kn:.1f} kn -- candidate drifting mine or debris",
                terms=terms,
                recommended_action=ActionClass.HAZARD_BROADCAST,
                consequence_class="hazard to all corridor traffic",
                hazard_only=True,
                visibility=c.visibility,
                provenance={"predicted_drift": {"set_deg": pred.set_deg, "rate_kn": pred.rate_kn}},
            )
        )
    return out


# --------------------------------------------------------------------------
# 4. Loitering / repeat survey near sensitive geometry
# --------------------------------------------------------------------------

def detect_loiter(
    scene: Scene,
    *,
    window_s: float = 90 * 60,
    max_net_displacement_nm: float = 1.5,
    min_path_nm: float = 4.0,
) -> list[Indicator]:
    out: list[Indicator] = []
    for c in scene.contacts:
        tr = c.track
        if tr is None or len(tr.points) < 6:
            continue
        recent = [p for p in tr.points if p.t >= scene.now - window_s]
        if len(recent) < 6:
            continue
        net = m_to_nm(haversine_m(recent[0].pos, recent[-1].pos))
        path = sum(
            m_to_nm(haversine_m(a.pos, b.pos)) for a, b in zip(recent, recent[1:])
        )
        if net > max_net_displacement_nm or path < min_path_nm:
            continue
        near_sensitive = scene.geofences.zones_containing(
            recent[-1].pos,
            kind=None,
        )
        kinds = {z.kind for z in near_sensitive}
        sensitive = kinds & {
            ZoneKind.PORT_APPROACH,
            ZoneKind.ANCHORAGE,
            ZoneKind.PLATFORM_EXCLUSION,
        }
        # also flag loiter within 3 nm of a platform exclusion zone
        plat = scene.geofences.nearest_zone(recent[-1].pos, ZoneKind.PLATFORM_EXCLUSION)
        if not sensitive and not (plat and plat[1] < 3.0):
            continue
        loc = ", ".join(sorted(k.value for k in sensitive)) or "offshore platform corridor"
        terms = [
            LedgerTerm(
                f"loitering {window_s / 3600:.1f} h near {loc}: {path:.1f} nm path, {net:.1f} nm net",
                W("LOITER_NEAR_SENSITIVE"),
                TermKind.INCRIMINATING,
                {"path_nm": round(path, 1), "net_nm": round(net, 2), "location": loc},
                key="LOITER_NEAR_SENSITIVE",
            )
        ]
        if not c.is_cooperative:
            terms.append(LedgerTerm("no manifest entry for a vessel loitering here",
                                    W("LOITER_UNCOOPERATIVE"), TermKind.INCRIMINATING, {},
                                    key="LOITER_UNCOOPERATIVE"))
        out.append(
            Indicator(
                kind="loiter",
                contact_id=c.contact_id,
                t=scene.now,
                summary=f"{c.name or c.contact_id} loitering near {loc}",
                terms=terms,
                recommended_action=ActionClass.TASK_PATROL if not c.is_cooperative else ActionClass.WARN_MASTER,
                consequence_class="pre-attack survey of sensitive infrastructure",
                provenance={"location": loc},
            )
        )
    return out


# --------------------------------------------------------------------------
# 5. Ship-to-ship transfer outside a designated anchorage
# --------------------------------------------------------------------------

def detect_sts(
    scene: Scene,
    *,
    max_separation_m: float = 120.0,
    max_speed_kn: float = 1.5,
    min_duration_s: float = 40 * 60,
) -> list[Indicator]:
    out: list[Indicator] = []
    contacts = [c for c in scene.contacts if c.track is not None]
    seen: set[frozenset[str]] = set()
    for i, a in enumerate(contacts):
        for b in contacts[i + 1 :]:
            pair = frozenset({a.contact_id, b.contact_id})
            if pair in seen:
                continue
            overlap = _paired_duration(a, b, max_separation_m, max_speed_kn)
            if overlap < min_duration_s:
                continue
            mid = a.last_pos
            if mid is None:
                continue
            if scene.geofences.zones_containing(mid, kind=ZoneKind.ANCHORAGE):
                continue
            seen.add(pair)
            terms = [
                LedgerTerm(
                    f"two tracks within {max_separation_m:.0f} m, matched near-zero speed, {overlap / 60:.0f} min, outside any anchorage",
                    W("STS_OUTSIDE_ANCHORAGE"),
                    TermKind.INCRIMINATING,
                    {"duration_s": round(overlap, 1), "pos": [mid.lat, mid.lon]},
                    key="STS_OUTSIDE_ANCHORAGE",
                )
            ]
            out.append(
                Indicator(
                    kind="ship_to_ship_transfer",
                    contact_id=a.contact_id,
                    t=scene.now,
                    summary=f"STS between {a.name or a.contact_id} and {b.name or b.contact_id} outside a designated anchorage",
                    terms=terms,
                    recommended_action=ActionClass.GENERATE_DOSSIER,
                    consequence_class="shadow-fleet cargo laundering (no time pressure)",
                    exposed=[b.contact_id],
                    provenance={"partner": b.contact_id},
                )
            )
    return out


# --------------------------------------------------------------------------
# 6. Gap-then-reappear consistent with an occupied-port round trip
# --------------------------------------------------------------------------

def detect_gap_then_reappear(
    scene: Scene,
    *,
    min_gap_s: float = 18 * 3600,
    max_gap_s: float = 96 * 3600,
) -> list[Indicator]:
    out: list[Indicator] = []
    for c in scene.contacts:
        tr = c.track
        if tr is None:
            continue
        for g in tr.gaps:
            if not (min_gap_s <= g.duration_s <= max_gap_s):
                continue
            # is a round trip to an occupied port geometrically plausible?
            plausible_port = None
            for port, (plat, plon) in scene.occupied_ports.items():
                port_pos = LatLon(plat, plon)
                d_out = m_to_nm(haversine_m(g.start_pos, port_pos))
                d_back = m_to_nm(haversine_m(port_pos, g.end_pos))
                steaming_h = (d_out + d_back) / 11.0  # ~11 kn shadow-fleet average
                if steaming_h <= g.duration_s / 3600.0 + 12.0:
                    plausible_port = port
                    break
            if plausible_port is None:
                continue
            terms = [
                LedgerTerm(
                    f"AIS gap {g.duration_s / 3600:.0f} h; round trip to {plausible_port} is geometrically plausible; reappeared near start",
                    W("GAP_THEN_REAPPEAR_OCCUPIED_PORT"),
                    TermKind.INCRIMINATING,
                    {"gap": g.to_dict(), "occupied_port": plausible_port},
                    key="GAP_THEN_REAPPEAR_OCCUPIED_PORT",
                )
            ]
            if g.classification.value == "unexplained":
                terms.append(LedgerTerm("the gap is otherwise unexplained",
                                        W("GAP_THEN_REAPPEAR_UNEXPLAINED"), TermKind.INCRIMINATING, {},
                                        key="GAP_THEN_REAPPEAR_UNEXPLAINED"))
            out.append(
                Indicator(
                    kind="gap_then_reappear",
                    contact_id=c.contact_id,
                    t=scene.now,
                    summary=f"{c.name or c.contact_id}: {g.duration_s / 3600:.0f} h silence consistent with a call at {plausible_port}",
                    terms=terms,
                    recommended_action=ActionClass.GENERATE_DOSSIER,
                    consequence_class="sanctions evasion / stolen cargo (no time pressure)",
                    provenance={"occupied_port": plausible_port, "gap": g.to_dict()},
                )
            )
    return out


ALL_DETECTORS = (
    detect_unassociated_fast_contact,
    detect_corridor_deviation,
    detect_drifting_object,
    detect_loiter,
    detect_sts,
    detect_gap_then_reappear,
)


def run_all(scene: Scene) -> list[Indicator]:
    out: list[Indicator] = []
    for det in ALL_DETECTORS:
        out.extend(det(scene))
    return out


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def zone_centroid(polygon: tuple[LatLon, ...]) -> LatLon:
    return LatLon(
        sum(p.lat for p in polygon) / len(polygon),
        sum(p.lon for p in polygon) / len(polygon),
    )


def _heading_towards(c: Contact, target: LatLon) -> bool:
    if c.last_pos is None or c.last_cog_deg is None:
        return False
    brg = initial_bearing_deg(c.last_pos, target)
    return abs(angular_diff_deg(c.last_cog_deg, brg)) < 45.0


def _paired_duration(a: Contact, b: Contact, max_sep_m: float, max_speed_kn: float) -> float:
    ta, tb = a.track, b.track
    if ta is None or tb is None:
        return 0.0
    t0 = max(ta.first_t, tb.first_t)
    t1 = min(ta.last_t, tb.last_t)
    if t1 <= t0:
        return 0.0
    dur = 0.0
    step = max((t1 - t0) / 60.0, 30.0)
    t = t0
    while t <= t1:
        pa, pb = ta.point_at(t), tb.point_at(t)
        if pa and pb:
            if haversine_m(pa.pos, pb.pos) <= max_sep_m and (pa.derived_sog_kn or 0) <= max_speed_kn and (
                pb.derived_sog_kn or 0
            ) <= max_speed_kn:
                dur += step
        t += step
    return dur
