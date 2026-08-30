"""Forensic mode: the signed, decomposable incident package (Section 4G).

"Forensic mode is the differentiator. Most teams will build only watch mode."

On an incident -- a strike, a near-miss, a suspected mine contact -- assemble
automatically: the victim's full track with gap provenance; every contact
within N nm in the preceding hour; camera/thermal stills with hashes; the
GNSS interference state; NAVTEX warnings in force; the nearest Sentinel-1
pass; the indicator timeline with the evidence ledger; an explicit
contra-evidence section; and a statement of limits.

Export in four shapes for four consumers, sign each, hash the raw evidence,
keep an append-only log.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .detectors import Indicator, run_all
from .geodesy import LatLon, haversine_m, m_to_nm
from .ledger import EmptyEvidenceError, EvidenceLedger, RejectedHypothesis
from .weights import weights
from .scene import Scene


class IncidentType(str, Enum):
    STRIKE = "strike"
    NEAR_MISS = "near_miss"
    MINE_CONTACT = "mine_contact"
    SUSPECTED_ATTACK = "suspected_attack"


@dataclass(frozen=True, slots=True)
class Incident:
    incident_id: str
    kind: IncidentType
    t: float
    pos: LatLon
    victim_mmsi: int | None = None
    victim_name: str | None = None
    narrative: str = ""


@dataclass(frozen=True, slots=True)
class Sentinel1Pass:
    scene_id: str
    acquired_t: float
    relative_orbit: int
    footprint_note: str
    cloud_note: str = "SAR: cloud-independent"


def _sha256(obj: Any) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


@dataclass(slots=True)
class ForensicPackage:
    incident: Incident
    generated_t: float
    aoi: str
    victim_track: dict[str, Any] | None
    nearby_contacts: list[dict[str, Any]]
    camera_stills: list[dict[str, Any]]
    gnss_interference: dict[str, Any]
    navtex_in_force: list[dict[str, Any]]
    sentinel1: list[dict[str, Any]]
    indicator_timeline: list[dict[str, Any]]
    evidence_ledger: dict[str, Any] | None
    contra_evidence: list[dict[str, Any]]
    considered_and_rejected: list[dict[str, Any]]
    limits: list[str]
    raw_evidence_hashes: dict[str, str]
    signature: str = ""

    def sign(self, signer: str = "maritime-sa/forensic/v0.1") -> "ForensicPackage":
        body = self.to_dict(include_signature=False)
        self.signature = f"{signer}:{_sha256(body)}"
        return self

    def verify(self) -> bool:
        if not self.signature or ":" not in self.signature:
            return False
        _, digest = self.signature.rsplit(":", 1)
        return digest == _sha256(self.to_dict(include_signature=False))

    def to_dict(self, *, include_signature: bool = True) -> dict[str, Any]:
        # The package is the document a loss adjuster, a sanctions desk or a
        # prosecutor reads. Both of these are required, non-empty, and the
        # serialiser refuses rather than emitting a one-sided case: a package
        # with no contra-evidence and no statement of limits is the shape a
        # reader is most likely to over-trust.
        if not self.contra_evidence and not self.considered_and_rejected:
            raise EmptyEvidenceError(
                f"forensic package for {self.incident.incident_id} carries neither "
                "contra-evidence nor considered-and-rejected hypotheses"
            )
        if not self.limits:
            raise EmptyEvidenceError(
                f"forensic package for {self.incident.incident_id} states no limits; "
                "every package must say what it could not determine"
            )

        d: dict[str, Any] = {
            "incident": {
                "incident_id": self.incident.incident_id,
                "kind": self.incident.kind.value,
                "t": self.incident.t,
                "pos": [self.incident.pos.lat, self.incident.pos.lon],
                "victim_mmsi": self.incident.victim_mmsi,
                "victim_name": self.incident.victim_name,
                "narrative": self.incident.narrative,
            },
            "generated_t": self.generated_t,
            "aoi": self.aoi,
            "victim_track": self.victim_track,
            "nearby_contacts": self.nearby_contacts,
            "camera_stills": self.camera_stills,
            "gnss_interference": self.gnss_interference,
            "navtex_in_force": self.navtex_in_force,
            "sentinel1": self.sentinel1,
            "indicator_timeline": self.indicator_timeline,
            "evidence_ledger": self.evidence_ledger,
            "contra_evidence": self.contra_evidence,
            "considered_and_rejected": self.considered_and_rejected,
            "limits": self.limits,
            "raw_evidence_hashes": self.raw_evidence_hashes,
            # Which weight set produced the numbers above. Lets a reader six
            # months from now tell "the evidence changed" from "we retuned".
            "weights_version": weights().version,
            "weights_hash": weights().sha256,
        }
        if include_signature:
            d["signature"] = self.signature
        return d


# --------------------------------------------------------------------------
# Export shapes -- four consumers (Section 4G)
# --------------------------------------------------------------------------

def export_underwriter(pkg: ForensicPackage) -> dict[str, Any]:
    """War-risk / P&I claim pack: what makes a premium defensible."""

    return {
        "shape": "underwriter_claim_pack",
        "incident_id": pkg.incident.incident_id,
        "vessel": pkg.incident.victim_name,
        "time_utc": pkg.incident.t,
        "position": [pkg.incident.pos.lat, pkg.incident.pos.lon],
        "loss_summary": pkg.incident.narrative,
        "threat_environment": {
            "gnss_interference": pkg.gnss_interference,
            "navtex_warnings_in_force": pkg.navtex_in_force,
            "hostile_contacts_within_1h": [
                c for c in pkg.nearby_contacts if c.get("posterior_db", -99) > 0
            ],
        },
        "attribution_confidence": pkg.evidence_ledger,
        "contra_evidence": pkg.contra_evidence,
        "considered_and_rejected": pkg.considered_and_rejected,
        "limits": pkg.limits,
        "evidence_integrity": {"hashes": pkg.raw_evidence_hashes, "signature": pkg.signature},
    }


def export_imo_flag_state(pkg: ForensicPackage) -> dict[str, Any]:
    return {
        "shape": "imo_flag_state_incident_report",
        "incident_id": pkg.incident.incident_id,
        "casualty_type": pkg.incident.kind.value,
        "vessel": {"name": pkg.incident.victim_name, "mmsi": pkg.incident.victim_mmsi},
        "when_where": {"t": pkg.incident.t, "pos": [pkg.incident.pos.lat, pkg.incident.pos.lon]},
        "victim_track": pkg.victim_track,
        "environmental_conditions": {
            "gnss": pkg.gnss_interference,
            "navtex": pkg.navtex_in_force,
        },
        "observations_inferences_hypotheses": pkg.indicator_timeline,
        "hypotheses_considered_and_rejected": pkg.considered_and_rejected,
        "undetermined": pkg.limits,
        "signature": pkg.signature,
    }


def export_sanctions_dossier(pkg: ForensicPackage) -> dict[str, Any]:
    return {
        "shape": "sanctions_designation_dossier",
        "incident_id": pkg.incident.incident_id,
        "candidate_vessels": [
            {
                "contact_id": c["contact_id"],
                "mmsi": c.get("mmsi"),
                "imo": c.get("imo"),
                "name": c.get("name"),
                "posterior_db": c.get("posterior_db"),
                "indicators": c.get("indicator_kinds", []),
            }
            for c in pkg.nearby_contacts
            if c.get("posterior_db", -99) > 0
        ],
        "pattern_evidence": pkg.indicator_timeline,
        "alternative_explanations_tested": pkg.considered_and_rejected,
        "provenance_hashes": pkg.raw_evidence_hashes,
        "signature": pkg.signature,
    }


def export_prosecutor_bundle(pkg: ForensicPackage) -> dict[str, Any]:
    return {
        "shape": "prosecutorial_evidence_bundle",
        "incident_id": pkg.incident.incident_id,
        "chain_of_custody": {
            "generated_t": pkg.generated_t,
            "raw_evidence_hashes": pkg.raw_evidence_hashes,
            "signature": pkg.signature,
            "append_only_log_ref": f"ledger://incidents/{pkg.incident.incident_id}",
        },
        "full_record": pkg.to_dict(),
        "explicit_contra_evidence": pkg.contra_evidence,
        "considered_and_rejected": pkg.considered_and_rejected,
        "statement_of_limits": pkg.limits,
    }


def export_summary(pkg: ForensicPackage) -> dict[str, Any]:
    """The one-page brief: what happened, what is known, what is not.

    The other four shapes are addressed to a recipient with a specific interest
    -- a premium, a flag state, a designation, a prosecution -- and each carries
    the full record because those readers need it. This one is for the duty
    commander who has ninety seconds, so it carries the findings and the limits
    and deliberately omits the raw record. The limits are not trimmed: a summary
    that drops them is the one shape of this document that could mislead.
    """

    return {
        "shape": "incident_summary",
        "incident_id": pkg.incident.incident_id,
        "vessel": pkg.incident.victim_name,
        "casualty_type": pkg.incident.kind.value,
        "time_utc": pkg.incident.t,
        "position": [pkg.incident.pos.lat, pkg.incident.pos.lon],
        "narrative": pkg.incident.narrative,
        "gnss_interference": pkg.gnss_interference,
        "nearby_contacts": [
            {k: c.get(k) for k in ("contact_id", "name", "range_nm", "closest_t")}
            for c in pkg.nearby_contacts
        ],
        "navtex_warnings_in_force": len(pkg.navtex_in_force),
        "sentinel1_passes": len(pkg.sentinel1),
        "indicator_timeline": pkg.indicator_timeline,
        "explicit_contra_evidence": pkg.contra_evidence,
        "statement_of_limits": pkg.limits,
        "signature": pkg.signature,
    }


EXPORTS = {
    "summary": export_summary,
    "underwriter": export_underwriter,
    "imo": export_imo_flag_state,
    "sanctions": export_sanctions_dossier,
    "prosecutor": export_prosecutor_bundle,
}


# --------------------------------------------------------------------------
# Packager
# --------------------------------------------------------------------------

_APPEND_ONLY_LOG: list[dict[str, Any]] = []


def append_only_log() -> list[dict[str, Any]]:
    return list(_APPEND_ONLY_LOG)


def build_forensic_package(
    scene: Scene,
    incident: Incident,
    *,
    radius_nm: float = 10.0,
    lookback_s: float = 3600.0,
    sentinel1: list[Sentinel1Pass] | None = None,
) -> ForensicPackage:
    now = time.time()
    raw_hashes: dict[str, str] = {}

    # victim track + gap provenance
    victim_track = None
    if incident.victim_mmsi is not None and incident.victim_mmsi in scene.tracks:
        tr = scene.tracks[incident.victim_mmsi]
        victim_track = tr.to_dict()
        raw_hashes[f"victim_track:{incident.victim_mmsi}"] = _sha256(victim_track)

    # run the detectors once and index by contact
    indicators = run_all(scene)
    inds_by_contact: dict[str, list] = {}
    for ind in indicators:
        inds_by_contact.setdefault(ind.contact_id, []).append(ind)

    # every contact within N nm in the preceding hour
    nearby: list[dict[str, Any]] = []
    for c in scene.contacts:
        pos = c.last_pos
        if pos is None and c.track is not None:
            p = c.track.point_at(incident.t)
            pos = p.pos if p else None
        if pos is None:
            continue
        if m_to_nm(haversine_m(pos, incident.pos)) > radius_nm:
            continue
        if c.mmsi == incident.victim_mmsi:
            continue
        d = c.to_dict()
        # attach a mini-ledger for this contact from the detectors
        led = EvidenceLedger(contact_id=c.contact_id)
        c_inds = inds_by_contact.get(c.contact_id, [])
        for ind in c_inds:
            led.extend(ind.terms)
        if c.track is not None:
            for g in c.track.gaps:
                led.add(g.ledger_term())
        interference_present = scene.interference.present_at(pos.lat, pos.lon, incident.t)
        d["posterior_db"] = round(led.posterior_db(interference_present=interference_present), 1)
        d["indicator_kinds"] = sorted({ind.kind for ind in c_inds})
        nearby.append(d)
        raw_hashes[f"contact:{c.contact_id}"] = _sha256(d)

    # camera stills with hashes + sensor metadata
    stills: list[dict[str, Any]] = []
    for c in scene.contacts:
        for cam, et in c.eo_tracks:
            for det in et.detections:
                if abs(det.t - incident.t) > lookback_s:
                    continue
                meta = {
                    "camera_id": cam.camera_id,
                    "t": det.t,
                    "bearing_deg": round(det.bearing_deg(cam), 2),
                    "is_thermal": cam.is_thermal,
                    "hfov_deg": cam.hfov_deg,
                    "image_wh": [cam.image_width_px, cam.image_height_px],
                    "visibility": det.visibility,
                    "detection": det.to_dict(),
                }
                still_hash = _sha256(meta)
                meta["sha256"] = still_hash
                meta["frame_uri"] = f"evidence://frames/{cam.camera_id}/{int(det.t)}.png"
                stills.append(meta)
                raw_hashes[f"still:{cam.camera_id}:{int(det.t)}"] = still_hash

    # GNSS interference state at that time and place
    isample = scene.interference.sample(incident.pos.lat, incident.pos.lon, incident.t)
    gnss = isample.to_dict()
    raw_hashes["gnss_interference"] = _sha256(gnss)

    # NAVTEX in force
    navtex = [z.to_dict() for z in scene.geofences.navtex_in_force(incident.t)]
    raw_hashes["navtex_in_force"] = _sha256(navtex)

    # nearest Sentinel-1 pass before and after
    s1 = []
    for p in sentinel1 or []:
        s1.append(
            {
                "scene_id": p.scene_id,
                "acquired_t": p.acquired_t,
                "relative_orbit": p.relative_orbit,
                "delta_to_incident_s": round(p.acquired_t - incident.t, 1),
                "footprint_note": p.footprint_note,
                "cloud_note": p.cloud_note,
            }
        )
    s1.sort(key=lambda x: abs(x["delta_to_incident_s"]))
    raw_hashes["sentinel1"] = _sha256(s1)

    # indicator timeline with the evidence ledger
    timeline = sorted(
        (ind.to_dict() for ind in indicators),
        key=lambda x: (x["t"], x["contact_id"]),
    )
    raw_hashes["indicator_timeline"] = _sha256(timeline)

    # victim-focused ledger + contra-evidence section
    victim_ledger = None
    contra: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    if incident.victim_mmsi is not None:
        vled = EvidenceLedger(contact_id=str(incident.victim_mmsi), hypothesis="victim vessel was attacked (not a mechanical/self-inflicted loss)")
        for ind in indicators:
            vc = scene.contact(ind.contact_id)
            if vc and vc.mmsi == incident.victim_mmsi:
                vled.extend(ind.terms)
        vled.extend_rejected(_victim_rejections(scene, incident))
        victim_ledger = vled.to_dict()
        contra = victim_ledger["contra_evidence"]
        rejected = victim_ledger["considered_and_rejected"]

    # statement of limits -- everything the system could not determine
    limits = _limits(scene, incident, stills, s1, isample)

    pkg = ForensicPackage(
        incident=incident,
        generated_t=now,
        aoi=scene.aoi_name,
        victim_track=victim_track,
        nearby_contacts=sorted(nearby, key=lambda c: c.get("posterior_db", -99), reverse=True),
        camera_stills=sorted(stills, key=lambda s: s["t"]),
        gnss_interference=gnss,
        navtex_in_force=navtex,
        sentinel1=s1,
        indicator_timeline=timeline,
        evidence_ledger=victim_ledger,
        contra_evidence=contra,
        considered_and_rejected=rejected,
        limits=limits,
        raw_evidence_hashes=raw_hashes,
    ).sign()

    _APPEND_ONLY_LOG.append(
        {
            "t": now,
            "incident_id": incident.incident_id,
            "signature": pkg.signature,
            "evidence_hash_count": len(raw_hashes),
        }
    )
    return pkg


def _victim_rejections(scene, incident) -> list[RejectedHypothesis]:
    """Innocent explanations for the loss that the held data actually rules out.

    Only what was tested goes in here. An alternative the system had no data to
    examine belongs in the statement of limits instead -- writing it as
    "considered and rejected" would claim an examination that never happened.
    """

    out: list[RejectedHypothesis] = []

    zones = scene.geofences.zones_containing(incident.pos, incident.t)
    hazard = [z for z in zones if z.kind.value in ("mine_danger", "hazard")]
    if hazard:
        out.append(
            RejectedHypothesis(
                "the loss was unrelated to any declared hazard",
                "the incident position lies inside "
                + ", ".join(z.name or z.zone_id for z in hazard)
                + ", in force at the time",
                {"zones": [z.to_dict() for z in hazard]},
            )
        )
    elif scene.geofences.navtex_in_force(incident.t):
        out.append(
            RejectedHypothesis(
                "the vessel struck a hazard inside a declared danger area",
                f"{len(scene.geofences.navtex_in_force(incident.t))} NAVTEX zone(s) were in force "
                "at the incident time and none contains the incident position",
                {"incident_pos": [incident.pos.lat, incident.pos.lon]},
            )
        )

    track = scene.tracks.get(incident.victim_mmsi) if incident.victim_mmsi is not None else None
    if track is not None:
        for g in track.gaps:
            out.extend(g.rejected_hypotheses())

    return out


def _limits(scene, incident, stills, s1, isample) -> list[str]:
    out = [
        "The coastal EO/thermal feed and its geolocation accuracy are SIMULATED in this build.",
        "The declared transit manifest is reconstructed from public arrival data, not the classified caravan plan.",
        "Satellite AIS, coastal radar, and real air-defence status are UNAVAILABLE and not represented.",
        "This package classifies and prioritises. It does not assert intent and contains no engagement recommendation.",
    ]
    if not stills:
        out.append("No camera detections in the lookback window: the optical picture at incident time is BLIND, not CLEAR.")
    if isample.unknown:
        out.append("GNSS interference state at the incident cell is UNKNOWN (high estimator variance), not established as absent.")
    if not s1:
        out.append("No Sentinel-1 pass within the retained window; SAR corroboration is not available for this incident.")
    if incident.victim_mmsi is None or incident.victim_mmsi not in scene.tracks:
        out.append("No AIS track for the victim vessel was held: victim kinematics before the incident are not reconstructable from this data.")
    return out
