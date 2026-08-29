"""Wire the pieces together: ingest -> tracks -> fusion -> ledger -> queue.

This is the "Fusion + rules engine" box in the architecture diagram
(build plan Section 5). Watch mode returns the ranked dispatch queue plus
the per-contact evidence; forensic mode returns the signed package.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .ais import AisFeed, AisPositionReport
from .detectors import ActionClass, Indicator, run_all
from .eo import Camera, EoTrack
from .forensic import ForensicPackage, Incident, Sentinel1Pass, build_forensic_package
from .geodesy import LatLon, haversine_m, initial_bearing_deg, m_to_nm
from .identity import mmsi_flag
from .ledger import EvidenceLedger, LedgerTerm, RejectedHypothesis, TermKind
from .prioritisation import PrioritisationResult, prioritise
from .scene import Scene
from .spoofing import GnssAssessment, NeighbourhoodAssessment, PeerObservation, assess_gnss, neighbourhood_assessment

_NEIGHBOURHOOD_RADIUS_NM = 40.0
_NEIGHBOURHOOD_WIDE_RADIUS_NM = _NEIGHBOURHOOD_RADIUS_NM * 2.0
_NEIGHBOURHOOD_WINDOW_S = 20 * 60


def _norm_name(name: str | None) -> str:
    return "".join(c for c in (name or "").upper() if c.isalnum())


def _report_near(reports: list[AisPositionReport], t: float) -> AisPositionReport | None:
    if not reports:
        return None
    return min(reports, key=lambda r: abs(r.t - t))


def _is_anomalous(reports: list[AisPositionReport], t: float) -> bool:
    r = _report_near(reports, t)
    if r is None:
        return False
    if r.utc_second is not None and r.utc_second >= 60:
        return True
    if r.position_accuracy is False:
        return True
    window = [x for x in reports if abs(x.t - t) <= 30 * 60]
    if len(window) >= 4:
        span_m = max(haversine_m(window[0].pos, x.pos) for x in window)
        if span_m < 30.0 and window[-1].t - window[0].t > 15 * 60:
            return True  # frozen position, advancing timestamps
    return False


def _neighbourhood_peers(
    feed: AisFeed,
    suspect_mmsi: int,
    suspect_pos: LatLon,
    suspect_t: float,
    suspect_flag: str | None,
    *,
    radius_nm: float,
) -> list[PeerObservation]:
    """Every track in range, with the flag and bearing data the independence
    and anisotropy guards need (build plan tech-doc Section 6.4 guards --
    peer-set independence and the directional check).
    """

    by = feed.by_mmsi()
    out: list[PeerObservation] = []
    for mmsi, reports in by.items():
        if mmsi == suspect_mmsi:
            continue
        anchor = _report_near(reports, suspect_t)
        if anchor is None or abs(anchor.t - suspect_t) > _NEIGHBOURHOOD_WINDOW_S:
            continue
        if m_to_nm(haversine_m(anchor.pos, suspect_pos)) > radius_nm:
            continue
        out.append(
            PeerObservation(
                mmsi=mmsi,
                anomalous=_is_anomalous(reports, suspect_t),
                bearing_from_suspect_deg=initial_bearing_deg(suspect_pos, anchor.pos),
                same_flag=(suspect_flag is not None and mmsi_flag(mmsi) == suspect_flag),
            )
        )
    return out


def _neighbourhood_for(
    feed: AisFeed, suspect_mmsi: int, suspect_pos: LatLon, suspect_t: float, p_ambient: float
) -> NeighbourhoodAssessment:
    """Independence-filtered neighbourhood assessment, widening the search
    radius once if the naive read is about to call the hull ISOLATED
    (incriminating) on a set of confirming peers that all sit in one bearing
    sector from it.

    The widen only applies on that branch, not on a REGIONAL read: a real
    regional GNSS-denial footprint sits along a coastline or basin edge, so
    its affected peers are anisotropic from plain geography, not because it
    is secretly a narrow jammer lobe. Retrying there would flip a correct
    exoneration. The tech-doc concern -- a lone hull sitting inside a
    jammer's narrow lobe getting wrongly cleared as ISOLATED-but-actually-
    covered -- only applies when the naive result is about to incriminate.
    """

    suspect_flag = mmsi_flag(suspect_mmsi)
    peers = _neighbourhood_peers(
        feed, suspect_mmsi, suspect_pos, suspect_t, suspect_flag, radius_nm=_NEIGHBOURHOOD_RADIUS_NM
    )
    assessment = neighbourhood_assessment(peers, p_ambient=max(p_ambient, 0.3))
    if assessment.anisotropic and assessment.result.llr_db > 0:
        wide_peers = _neighbourhood_peers(
            feed, suspect_mmsi, suspect_pos, suspect_t, suspect_flag, radius_nm=_NEIGHBOURHOOD_WIDE_RADIUS_NM
        )
        return neighbourhood_assessment(wide_peers, p_ambient=max(p_ambient, 0.3), radius_widened=True)
    return assessment


def _duplicate_identity_positions(
    feed: AisFeed, suspect_mmsi: int, suspect_t: float
) -> list[tuple[LatLon, float]]:
    statics = feed.static_by_mmsi()
    me = statics.get(suspect_mmsi)
    if me is None:
        return []
    by = feed.by_mmsi()
    out: list[tuple[LatLon, float]] = []
    for mmsi, st in statics.items():
        if mmsi == suspect_mmsi:
            continue
        same = (me.imo is not None and st.imo == me.imo) or (
            me.name and _norm_name(st.name) == _norm_name(me.name)
        )
        if not same:
            continue
        anchor = _report_near(by.get(mmsi, []), suspect_t)
        if anchor is not None:
            out.append((anchor.pos, anchor.t))
    return out


def _duplicate_mmsi_positions(reports: list[AisPositionReport]) -> list[tuple[LatLon, float]]:
    out: list[tuple[LatLon, float]] = []
    reps = sorted(reports, key=lambda r: r.t)
    for i, a in enumerate(reps):
        for b in reps[i + 1 :]:
            if b.t - a.t > 15 * 60:
                break
            if m_to_nm(haversine_m(a.pos, b.pos)) > 5.0:
                out.append((a.pos, a.t))
    return out


@dataclass(slots=True)
class WatchResult:
    scene: Scene
    indicators: list[Indicator]
    gnss: dict[str, GnssAssessment]
    prioritisation: PrioritisationResult

    def to_dict(self) -> dict[str, Any]:
        return {
            "now": self.scene.now,
            "aoi": self.scene.aoi_name,
            "queue": self.prioritisation.to_dict(),
            "gnss": {cid: a.to_dict() for cid, a in self.gnss.items()},
            "indicators": [i.to_dict() for i in self.indicators],
        }


def assess_all_gnss(scene: Scene, feed: AisFeed | None) -> dict[str, GnssAssessment]:
    if feed is None:
        return {}
    by = feed.by_mmsi()
    out: dict[str, GnssAssessment] = {}
    for c in scene.contacts:
        if c.mmsi is None or c.mmsi not in by:
            continue
        reports = by[c.mmsi]
        anchor = _report_near(reports, scene.now)
        if anchor is None:
            continue
        pos = anchor.pos
        isample = scene.interference.sample(pos.lat, pos.lon, scene.now)
        # The neighbourhood test only means something for a contact that
        # itself exhibits the anomaly (tech doc: "let k of them exhibit the
        # same anomaly class"). Running it on a clean track manufactures a
        # false "isolated adversary" verdict.
        nb_assessment: NeighbourhoodAssessment | None = None
        if _is_anomalous(reports, scene.now):
            p_amb = isample.mean if isample is not None else 0.6
            nb_assessment = _neighbourhood_for(feed, c.mmsi, pos, scene.now, p_amb)
        cam_track: tuple[Camera, EoTrack] | None = c.eo_tracks[0] if c.eo_tracks else None
        assessment = assess_gnss(
            contact_id=c.contact_id,
            reports=reports,
            declared_loa_m=(c.manifest.transit.declared_loa_m if c.manifest else None),
            observed_loa_m=c.observed_loa_m,
            imo=c.imo,
            duplicate_mmsi_positions=_duplicate_mmsi_positions(reports),
            duplicate_identity_positions=_duplicate_identity_positions(feed, c.mmsi, scene.now),
            # nb_assessment.result.n is >= 1 even with zero real peers --
            # neighbourhood_test() clamps it internally so the binomial math
            # never divides by zero. Gating on n_peers_seen (the actual,
            # unclamped count) is what tells "no peers at all" apart from
            # "one peer, zero anomalous"; gating on result.n would fabricate
            # an ISOLATED verdict out of a contact with no neighbours in
            # range, which is exactly the false accusation this test exists
            # to avoid.
            neighbourhood_k=nb_assessment.result.k if nb_assessment and nb_assessment.n_peers_seen > 0 else None,
            neighbourhood_n=nb_assessment.result.n if nb_assessment and nb_assessment.n_peers_seen > 0 else None,
            neighbourhood_independence_ok=nb_assessment.independence_ok if nb_assessment else True,
            neighbourhood_anisotropic=nb_assessment.anisotropic if nb_assessment else False,
            neighbourhood_radius_widened=nb_assessment.radius_widened if nb_assessment else False,
            interference=isample,
            cam=cam_track[0] if cam_track else None,
            eo_track=cam_track[1] if cam_track else None,
        )
        out[c.contact_id] = assessment
    return out


def _gnss_indicators(scene: Scene, assessments: dict[str, GnssAssessment]) -> list[Indicator]:
    """Turn a GNSS assessment into a queue-visible indicator.

    The demo (Section 7 step 3) needs *both* verdicts on screen: the hull the
    system downgrades with an exculpatory note, and the one it upgrades.
    """

    out: list[Indicator] = []
    for cid, a in assessments.items():
        if not a.terms:
            continue
        led = EvidenceLedger(contact_id=cid)
        led.extend(a.terms)
        interference_present = bool(a.interference and a.interference.present)
        db = led.posterior_db(interference_present=interference_present)
        net = db - led.prior_db
        jam_immune_hit = led.has_jam_immune_incrimination()

        contact = scene.contact(cid)
        mmsi_verified = bool(
            contact and contact.manifest and contact.manifest.matched_on == "mmsi"
        )
        dup_identity = any(
            t.provenance.get("anomaly_class") == "duplicate_mmsi" for t in a.terms
        )

        # Fingerprint-only evidence is supporting, not sufficient: it must not
        # by itself create a queue entry (build plan Section 10: "Everything
        # looks spoofed"). Raise the alert only on jamming-immune proof or a
        # strong isolated-neighbourhood result.
        if mmsi_verified and dup_identity:
            # This hull is on the manifest by MMSI; the collision is another
            # station wearing its identity. Record it, point the dossier at
            # the impostor, do not dispatch against the victim.
            out.append(
                Indicator(
                    kind="gnss_identity_theft_victim",
                    contact_id=cid,
                    t=scene.now,
                    summary="this manifested hull's identity is being broadcast by a second, unmanifested MMSI",
                    terms=list(a.terms),
                    recommended_action=ActionClass.NONE,
                    consequence_class="single manifested hull off course",
                    provenance={"gnss": a.to_dict()},
                )
            )
        elif jam_immune_hit or net > 6.0:
            summary = "identity/position spoofing indicators present"
            if jam_immune_hit:
                summary += " (jamming-immune -- not explained by GNSS denial)"
            out.append(
                Indicator(
                    kind="gnss_spoofing_suspected",
                    contact_id=cid,
                    t=scene.now,
                    summary=summary,
                    terms=list(a.terms),
                    recommended_action=ActionClass.GENERATE_DOSSIER,
                    consequence_class="single manifested hull off route",
                    provenance={"gnss": a.to_dict()},
                )
            )
        elif net < -4.0 and interference_present:
            out.append(
                Indicator(
                    kind="gnss_denial_environment",
                    contact_id=cid,
                    t=scene.now,
                    summary="position anomaly attributed to regional GNSS denial (exculpated, not an alert)",
                    terms=list(a.terms),
                    recommended_action=ActionClass.NONE,
                    consequence_class="single manifested hull off course",
                    provenance={"gnss": a.to_dict()},
                )
            )
    return out


def run_watch(scene: Scene, feed: AisFeed | None = None) -> WatchResult:
    gnss = assess_all_gnss(scene, feed)
    indicators = run_all(scene)
    indicators.extend(_gnss_indicators(scene, gnss))
    extra_terms = {cid: list(a.terms) for cid, a in gnss.items()}
    # avoid double-counting: gnss terms already ride on gnss_* indicators
    for ind in indicators:
        if ind.kind.startswith("gnss_"):
            extra_terms.pop(ind.contact_id, None)
    # Rejections ride separately from terms: they are not double-counted when a
    # gnss indicator already carries the terms, and a contact still owes its
    # considered-and-rejected list either way.
    extra_rejected = {cid: list(a.rejected) for cid, a in gnss.items()}
    result = prioritise(scene, indicators, extra_terms=extra_terms, extra_rejected=extra_rejected)
    return WatchResult(scene=scene, indicators=indicators, gnss=gnss, prioritisation=result)


def run_forensic(
    scene: Scene, incident: Incident, sentinel1: list[Sentinel1Pass] | None = None
) -> ForensicPackage:
    return build_forensic_package(scene, incident, sentinel1=sentinel1)


# --------------------------------------------------------------------------
# evidence card (text) -- what the operator sees in the drawer
# --------------------------------------------------------------------------

def evidence_card(result: WatchResult, contact_id: str) -> str:
    scene = result.scene
    contact = scene.contact(contact_id)
    qitem = next((q for q in result.prioritisation.queue + result.prioritisation.suppressed
                  if q.contact_id == contact_id), None)
    lines: list[str] = []
    lines.append("=" * 64)
    title = contact.name or contact_id if contact else contact_id
    lines.append(f"EVIDENCE CARD  --  {title}  ({contact_id})")
    lines.append("=" * 64)
    if contact is not None:
        lines.append(
            f"kind={contact.kind.value}  manifested={contact.is_manifested}  "
            f"cooperative={contact.is_cooperative}  night={contact.night}  visibility={contact.visibility:.2f}"
        )
        if contact.last_pos is not None:
            lines.append(
                f"last fix: {contact.last_pos.lat:.4f},{contact.last_pos.lon:.4f}  "
                f"SOG {contact.last_sog_kn or 0:.1f} kn  COG {contact.last_cog_deg or 0:.0f}deg"
            )
        for note in contact.notes:
            lines.append(f"  note: {note}")
    lines.append("-" * 64)
    inds = [i for i in result.indicators if i.contact_id == contact_id]
    if inds:
        lines.append("INDICATORS")
        for i in inds:
            dl = "" if i.deadline_t is None else f"  [deadline in {int(i.deadline_t - i.t)} s]"
            lines.append(f"  * {i.kind}: {i.summary}{dl}")
            lines.append(f"      -> recommended: {i.recommended_action.value}  ({i.consequence_class})")
    else:
        lines.append("INDICATORS: none")
    lines.append("-" * 64)
    if qitem is not None:
        led = EvidenceLedger(contact_id=contact_id)
        for t in qitem.ledger["terms"]:
            led.add(LedgerTerm(t["name"], t["delta_db"], TermKind(t["kind"]),
                               t.get("provenance", {}), t.get("jam_immune", False),
                               t.get("requires_interference", False), t.get("key")))
        # The considered-and-rejected list is half the card. Rebuilding only
        # the terms would print the prosecution case on its own.
        led.extend_rejected([
            RejectedHypothesis(r["hypothesis"], r["rejected_because"], r.get("provenance", {}))
            for r in qitem.ledger.get("considered_and_rejected", [])
        ])
        lines.append(led.render_table(interference_present=qitem.interference_present))
        lines.append("-" * 64)
        lines.append(f"QUEUE: rank {qitem.rank}  priority {qitem.priority:.3f}  "
                     f"action={qitem.recommended_action.value}  feasible={qitem.action_feasible}"
                     f"  abstain={qitem.abstain}")
        for r in qitem.rationale:
            lines.append(f"  - {r}")
    contra = [t for q in [qitem] if q for t in q.ledger.get("contra_evidence", [])]
    if contra:
        lines.append("-" * 64)
        lines.append("CONTRA-EVIDENCE (exculpatory)")
        for t in contra:
            lines.append(f"  - {t['name']}: {t['delta_db']:+.1f} dB")
    lines.append("=" * 64)
    return "\n".join(lines)
