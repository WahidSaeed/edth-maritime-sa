"""ORCHESTRATOR (§6.6).

Deterministic, exhaustive, table-driven decision surface. No ML (P1). Every
verdict is a sum of named evidence terms (P2) with considered-and-rejected
hypotheses (P3) and an explicit observability state (P4).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..config import thresholds
from ..enums import (
    CharacterClass,
    EvidenceCategory,
    GapClass,
    NeighborhoodClass,
    Observability,
    Verdict,
)
from ..evidence.ledger import Ledger, term_from_weights
from ..evidence.terms import EvidenceTerm, RejectedHypothesis
from ..models import Gap, InterferenceState
from .character import CharacterResult
from .identity import IdentityResult
from .implausibility import PIS
from .neighborhood import NeighborhoodResult

OBS, INF, HYP = EvidenceCategory.OBSERVATION, EvidenceCategory.INFERENCE, EvidenceCategory.HYPOTHESIS


@dataclass
class CameraFinding:
    fired: bool
    z: float
    reason: str
    source_refs: tuple[str, ...] = ()


@dataclass
class DiscriminatorResult:
    verdict: Verdict
    observability: Observability
    ledger: Ledger
    rejected: list[RejectedHypothesis] = field(default_factory=list)
    limits: list[str] = field(default_factory=list)
    decision_row: str = ""

    @property
    def posterior(self):
        return self.ledger.posterior()


def _band(intf: InterferenceState) -> str:
    if intf.confidence == 0:
        return "unknown"
    return "high" if intf.index >= thresholds().interference.high_index else "low"


def discriminate(mmsi: int, *, observability: Observability, pis: PIS, identity: IdentityResult,
                 character: CharacterResult | None = None, neighborhood: NeighborhoodResult | None = None,
                 interference: InterferenceState | None = None, camera: CameraFinding | None = None,
                 gap: Gap | None = None, prior_clean_history_30d: bool = False,
                 source_refs: tuple[str, ...] = ()) -> DiscriminatorResult:
    t = thresholds()
    led = Ledger(prior_db=t.ledger.prior_db)
    rejected: list[RejectedHypothesis] = []
    limits: list[str] = []

    if prior_clean_history_30d:
        led.add(term_from_weights("PRIOR_CLEAN_HISTORY_30D", INF))

    if observability is Observability.BLIND:
        return DiscriminatorResult(
            Verdict.ABSTAIN, observability, led,
            [RejectedHypothesis("ALL", "no observability — system declines to guess")],
            ["No usable observation of this vessel in the window."], "BLIND")

    _identity_terms(identity, led, rejected, source_refs)
    _gap_terms(gap, led, rejected)

    nb = neighborhood.klass if neighborhood else NeighborhoodClass.INSUFFICIENT_PEERS
    ch = character.klass if character else CharacterClass.NEUTRAL
    intf = interference or InterferenceState(0.0, (), 0.0)
    band = _band(intf)
    camera_fired = camera is not None and camera.fired

    # PIS floor: nothing wrong with the position. A well-executed spoof has LOW
    # PIS (smooth, perfect tracks) — so a synthetic character signature or a
    # camera bearing-rate contradiction blocks exoneration on PIS alone.
    if pis.score < t.pis.floor and ch is not CharacterClass.SYNTHETIC and not camera_fired:
        rejected.append(RejectedHypothesis(
            "POSITION_FABRICATED", f"PIS {pis.score:.2f} below floor {t.pis.floor} — position is plausible"))
        if character is not None and character.signatures:
            rejected.append(RejectedHypothesis(
                "SYNTHETIC_CHARACTER",
                f"weak synthetic markers {list(character.signatures)} but class is {ch.value}"))
        if identity.clean:
            verdict, row = Verdict.TRUSTED, "PIS<floor / identity clean"
        else:
            verdict, row = Verdict.IDENTITY_ANOMALY, "PIS<floor / identity dirty"
        return DiscriminatorResult(verdict, observability, led, rejected,
                                   limits or ["Position within tolerance; no anomaly to attribute."], row)

    _record_pis(pis, led, source_refs)

    if camera is not None:
        if camera.fired:
            led.add(term_from_weights("CAMERA_CONTRADICTION", OBS, source_refs=camera.source_refs, z=camera.z))
        else:
            rejected.append(RejectedHypothesis("CAMERA_CONTRADICTION", camera.reason))
    else:
        limits.append("No camera coverage at this bearing at this time.")

    _character_terms(character, led, rejected)
    _environment_terms(neighborhood, interference, led, rejected)

    verdict, row = _decide(nb, ch, band, camera)
    if verdict is Verdict.ABSTAIN and row.startswith("contradiction"):
        limits.append("Evidence is internally contradictory — escalated to the watch officer as a question, not a finding.")

    if not rejected:
        rejected.append(RejectedHypothesis("NONE_CONSIDERED", "BUG: a verdict with no rejected hypotheses"))
    if not limits:
        limits.append("Verdict computed from AIS-only observation in this window.")
    return DiscriminatorResult(verdict, observability, led, rejected, limits, row)


def _identity_terms(identity: IdentityResult, led, rejected, refs) -> None:
    if not identity.mmsi_valid:
        led.add(term_from_weights("INVALID_MMSI_STRUCTURE", OBS, source_refs=refs,
                                  reason=identity.computed_from.get("mmsi_reason", "invalid")))
    if identity.imo_valid is False:
        led.add(term_from_weights("INVALID_IMO_CHECKSUM", OBS, source_refs=refs,
                                  imo=identity.computed_from.get("imo")))
    if identity.duplicate:
        led.add(term_from_weights("DUPLICATE_MMSI_SIMULTANEOUS", OBS, source_refs=refs,
                                  separation_km=(identity.computed_from.get("duplicate_separation_m") or 0) / 1000.0,
                                  dt_min=5.0))
    if identity.churn_count >= 2:
        led.add(term_from_weights("IDENTITY_CHURN_HIGH", INF, changes=identity.churn_count))
    if identity.clean:
        led.add(term_from_weights("IDENTITY_FULLY_VALID", INF))
        rejected.append(RejectedHypothesis("IDENTITY_ANOMALY", "MMSI+IMO structurally valid, no churn, no duplicate"))


_GAP_TERM = {
    GapClass.UNEXPLAINED: ("GAP_UNEXPLAINED", INF),
    GapClass.COVERAGE: ("GAP_COVERAGE", INF),
    GapClass.SLOT_COLLISION: ("GAP_SLOT_COLLISION", INF),
    GapClass.STATIONARY_MOORED: ("GAP_STATIONARY_MOORED", INF),
    GapClass.TRANSMITTER_FAULT: ("GAP_TRANSMITTER_FAULT", INF),
}


def _gap_terms(gap: Gap | None, led, rejected) -> None:
    if gap is None:
        return
    if gap.classification is GapClass.DEFENSIVE_SILENCE:
        strength = gap.rationale.get("T4_strength", "INFERRED")
        key = "GAP_DEFENSIVE_SILENCE_MANIFESTED" if strength == "MANIFESTED" else "GAP_DEFENSIVE_SILENCE_INFERRED"
        led.add(term_from_weights(key, INF))
        rejected.append(RejectedHypothesis(
            "GAP_UNEXPLAINED",
            f"silence attributed to defensive practice ({strength.lower()}); conf {gap.confidence}"))
        return
    key, cat = _GAP_TERM.get(gap.classification, (None, INF))
    if key is None:
        return
    dur_min = (gap.duration_s or 0) / 60.0
    led.add(term_from_weights(key, cat, duration_min=dur_min,
                              p_recv=gap.rationale.get("T1_coverage", {}).get("p_reception"),
                              rho=gap.rationale.get("T2_slot_collision", {}).get("density"),
                              drift_m=gap.rationale.get("T3_stationary_moored", {}).get("drift_m") or 0.0))
    if gap.classification is not GapClass.UNEXPLAINED:
        rejected.append(RejectedHypothesis("GAP_UNEXPLAINED",
                        f"silence explained: {gap.classification.value} (conf {gap.confidence})"))


def _record_pis(pis: PIS, led, refs) -> None:
    led.add(EvidenceTerm.make("POSITION_CHECK", 0.0, OBS, source_refs=refs,
                              score=pis.score, a=pis.score_a_kinematic, b=pis.score_b_land,
                              c=pis.score_c_self_consistency, d=pis.score_d_contradiction))


def _character_terms(character: CharacterResult | None, led, rejected) -> None:
    if character is None:
        return
    kw = {
        "SUB_NOISE_JITTER": dict(sigma_m=character.residual_sigma_m),
        "GRID_QUANTIZATION": dict(chi2_p=character.computed_from.get("grid_quantization_p")),
        "CONSTANT_DELTA": dict(cv=character.computed_from.get("constant_delta_cv")),
        "CIRCLE_SIGNATURE": dict(**(character.computed_from.get("circle") or {})),
        "FROZEN_POSITION": dict(n_fixes=thresholds().character.frozen_min_fixes),
        "TELEPORT_WITH_COHERENCE": {},
    }
    for sig in character.signatures:
        led.add(term_from_weights(sig, INF, **kw.get(sig, {})))
    if "NATURAL_NOISE_SIGNATURE" in character.natural_markers:
        led.add(term_from_weights("NATURAL_NOISE_SIGNATURE", INF))
        rejected.append(RejectedHypothesis(
            "SUB_NOISE_JITTER",
            f"residual sigma {character.residual_sigma_m:.1f} m — above GPS noise floor, "
            "consistent with natural degradation"))


def _environment_terms(neighborhood: NeighborhoodResult | None, interference, led, rejected) -> None:
    if neighborhood is not None:
        cf = neighborhood.computed_from
        if neighborhood.klass is NeighborhoodClass.REGIONAL:
            led.add(term_from_weights("NEIGHBORHOOD_REGIONAL", INF, affected=cf.get("affected"),
                                      peers=cf.get("peers"), radius_nm=neighborhood.radius_nm))
            rejected.append(RejectedHypothesis(
                "ISOLATED_ANOMALY",
                f"affected_fraction {neighborhood.affected_fraction:.2f} exceeds isolation threshold "
                f"{cf.get('isolated_frac')} — {cf.get('affected')}/{cf.get('peers')} peers show the same degradation"))
        elif neighborhood.klass is NeighborhoodClass.ISOLATED:
            led.add(term_from_weights("ISOLATED_ANOMALY", INF, affected=cf.get("affected"), peers=cf.get("peers")))
            rejected.append(RejectedHypothesis(
                "NEIGHBORHOOD_REGIONAL",
                f"affected_fraction {neighborhood.affected_fraction:.2f} below isolation threshold {cf.get('isolated_frac')}"))
    if interference is not None and interference.confidence > 0:
        if interference.index >= thresholds().interference.high_index:
            led.add(term_from_weights("REGIONAL_INTERFERENCE_ACTIVE", INF, index=interference.index))
        else:
            rejected.append(RejectedHypothesis(
                "REGIONAL_INTERFERENCE_ACTIVE",
                f"interference index {interference.index:.2f} below {thresholds().interference.high_index}"))


_TABLE: dict[tuple[str, str, str], tuple[Verdict, str]] = {
    ("REGIONAL", "NATURAL", "high"): (Verdict.ENV_DEGRADED, "REGIONAL/natural/high -> ENV_DEGRADED"),
    ("REGIONAL", "SYNTHETIC", "high"): (Verdict.ABSTAIN, "contradiction: REGIONAL/synthetic/high"),
    ("ISOLATED", "SYNTHETIC", "low"): (Verdict.POSITION_FABRICATED, "ISOLATED/synthetic/low -> POSITION_FABRICATED"),
    ("ISOLATED", "NATURAL", "low"): (Verdict.ABSTAIN, "contradiction: ISOLATED/natural/low (possible narrow lobe)"),
}


def _decide(nb, ch, band: str, camera: CameraFinding | None) -> tuple[Verdict, str]:
    nb_s = nb.value if hasattr(nb, "value") else str(nb)
    ch_s = ch.value if hasattr(ch, "value") else str(ch)
    if camera is not None and camera.fired:
        return Verdict.POSITION_FABRICATED, "camera cross-check fired -> POSITION_FABRICATED"
    hit = _TABLE.get((nb_s, ch_s, band))
    if hit:
        return hit
    if nb_s in ("AMBIGUOUS", "INSUFFICIENT_PEERS"):
        return Verdict.ABSTAIN, f"{nb_s} neighborhood, no camera resolution -> ABSTAIN"
    if nb_s == "REGIONAL":
        return Verdict.ENV_DEGRADED, f"REGIONAL/{ch_s}/{band} -> ENV_DEGRADED (default regional)"
    if nb_s == "ISOLATED" and ch_s == "SYNTHETIC":
        return Verdict.POSITION_FABRICATED, f"ISOLATED/synthetic/{band} -> POSITION_FABRICATED"
    if nb_s == "ISOLATED":
        return Verdict.ABSTAIN, f"ISOLATED/{ch_s}/{band} -> ABSTAIN (insufficient to attribute)"
    return Verdict.ABSTAIN, f"uncovered ({nb_s}/{ch_s}/{band}) -> ABSTAIN"
