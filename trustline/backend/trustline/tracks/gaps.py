"""GAP CLASSIFIER (§5).

Every AIS silence is attributed to a cause. Default posture is exoneration:
UNEXPLAINED is the ONLY class that contributes positive LLR, reached only after
T1..T5 are each tested and rejected. `rationale` records every test's values —
fired or not — so the card can render "considered and rejected" (P3).

T4 DEFENSIVE_SILENCE has two strengths (§5.2):
  T4a MANIFESTED (conf 0.85) — an active transit_manifest row covers this MMSI
  T4b INFERRED   (conf 0.55) — merely looks commercial-normal in the corridor
They are separate ledger terms — "declared" vs "looks normal" is exactly the
distinction the evidence card exists to show.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..config import thresholds
from ..enums import GapClass
from ..geo import haversine_m
from ..models import Gap, VesselStatic
from .kinematics import implied_speed_kn


@dataclass
class GapContext:
    static: VesselStatic | None
    last_nav_status: int | None
    p_reception_at_last: float | None
    co_silent_vessels: int = 0
    local_density_10nm: int = 0
    starts_in_corridor_or_approach: bool = False
    identity_structurally_valid: bool = True
    plausible_service_speed_kn: float = 24.0
    manifested: bool = False               # T4a: active transit_manifest row
    prior_similar_gaps_7d: int = 0
    prior_indicators_ever: int = 0


@dataclass
class PendingGap:
    mmsi: int
    gap_start: datetime
    gap_end: datetime | None
    duration_s: int | None
    last_position: tuple[float, float]
    reappear_position: tuple[float, float] | None
    implied_speed_kn: float | None


def open_gap(mmsi, gap_start, gap_end, last_position, reappear_position) -> PendingGap:
    dur = int((gap_end - gap_start).total_seconds()) if gap_end else None
    implied = (implied_speed_kn(last_position, reappear_position, dur)
               if (reappear_position and dur) else None)
    return PendingGap(mmsi, gap_start, gap_end, dur, last_position, reappear_position, implied)


def classify(g: PendingGap, ctx: GapContext) -> Gap:
    t = thresholds()
    r: dict = {}

    r["T1_coverage"] = {"p_reception": ctx.p_reception_at_last, "co_silent": ctx.co_silent_vessels,
                        "poor_p": t.coverage.poor_p, "co_silence_n": t.coverage.co_silence_n}
    if ctx.p_reception_at_last is not None and ctx.p_reception_at_last < t.coverage.poor_p:
        return _mk(g, GapClass.COVERAGE, 0.9, r)
    if ctx.co_silent_vessels >= t.coverage.co_silence_n:
        return _mk(g, GapClass.COVERAGE, 0.85, r)

    r["T2_slot_collision"] = {"density": ctx.local_density_10nm, "duration_s": g.duration_s,
                              "density_n": t.slot.density_n, "max_duration_s": t.slot.max_duration_s}
    if ctx.local_density_10nm > t.slot.density_n and g.duration_s is not None and g.duration_s < t.slot.max_duration_s:
        return _mk(g, GapClass.SLOT_COLLISION, 0.7, r)

    drift = haversine_m(g.last_position, g.reappear_position) if g.reappear_position else None
    r["T3_stationary_moored"] = {"nav_status": ctx.last_nav_status, "drift_m": drift,
                                 "max_drift_m": t.stationary.max_drift_m}
    if ctx.last_nav_status in (1, 5) and drift is not None and drift < t.stationary.max_drift_m:
        return _mk(g, GapClass.STATIONARY_MOORED, 0.95, r)

    st = ctx.static.ship_type if ctx.static else None
    commercial = st is not None and t.defensive_silence.cargo_type_min <= st <= t.defensive_silence.cargo_type_max
    no_teleport = g.implied_speed_kn is None or g.implied_speed_kn <= ctx.plausible_service_speed_kn
    r["T4_defensive_silence"] = {
        "manifested": ctx.manifested, "ship_type": st, "commercial_normal": commercial,
        "in_corridor": ctx.starts_in_corridor_or_approach, "implied_speed_kn": g.implied_speed_kn,
        "did_not_teleport": no_teleport, "identity_valid": ctx.identity_structurally_valid,
    }
    if ctx.manifested and ctx.starts_in_corridor_or_approach and no_teleport:
        return _mk(g, GapClass.DEFENSIVE_SILENCE, t.defensive_silence.manifested_confidence,
                   {**r, "T4_strength": "MANIFESTED"})
    if commercial and ctx.starts_in_corridor_or_approach and no_teleport and ctx.identity_structurally_valid:
        return _mk(g, GapClass.DEFENSIVE_SILENCE, t.defensive_silence.inferred_confidence,
                   {**r, "T4_strength": "INFERRED"})

    r["T5_transmitter_fault"] = {"prior_gaps_7d": ctx.prior_similar_gaps_7d,
                                 "prior_indicators": ctx.prior_indicators_ever,
                                 "threshold": t.transmitter_fault.prior_gaps_7d}
    if ctx.prior_similar_gaps_7d >= t.transmitter_fault.prior_gaps_7d and ctx.prior_indicators_ever == 0:
        return _mk(g, GapClass.TRANSMITTER_FAULT, t.transmitter_fault.confidence, r)

    r["T6_unexplained"] = {"note": "all benign explanations tested and rejected"}
    return _mk(g, GapClass.UNEXPLAINED, 0.6, r)


def _mk(g: PendingGap, cls: GapClass, conf: float, rationale: dict) -> Gap:
    return Gap(g.mmsi, g.gap_start, g.gap_end, g.duration_s, g.last_position,
               g.reappear_position, g.implied_speed_kn, cls, conf, rationale)
