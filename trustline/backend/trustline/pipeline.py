"""End-to-end pipeline: a set of AisMessages + a timestamp -> per-vessel verdicts.

Wires §6.1 interference, §6.2 PIS, §6.3 character, §6.4 neighborhood, §6.5
identity, §5 gap classifier (with the synthetic manifest for T4a), and the §6.6
discriminator. Deterministic; no wall-clock (P5).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .config import aoi as _aoi
from .config import thresholds
from .enums import Observability
from .environment.interference import InterferenceLayer, derived_ais_index
from .geo import dist_to_polyline_m, point_in_ring
from .ingest.manifest import Manifest
from .integrity.character import character
from .integrity.discriminator import CameraFinding, DiscriminatorResult, discriminate
from .integrity.identity import validate_identity
from .integrity.implausibility import implausibility
from .integrity.neighborhood import Peer, neighborhood_verdict
from .models import AisMessage, Fix, VesselStatic
from .tracks.builder import Environment, build_track, classify_gaps
from .tracks.kinematics import is_infeasible


@dataclass
class VesselInput:
    mmsi: int
    messages: list[AisMessage]
    static: VesselStatic | None = None
    operator_key: str | None = None
    flag: int | None = None
    camera: CameraFinding | None = None
    prior_clean_history_30d: bool = False


@dataclass
class PipelineResult:
    mmsi: int
    result: DiscriminatorResult
    pis_score: float
    character_class: str
    neighborhood_class: str
    interference_index: float
    gap_class: str | None = None
    source_refs: list[str] = field(default_factory=list)


def _corridor():
    c = _aoi().get("corridor", {})
    return c.get("centreline", []), c.get("buffer_nm", 8)


def _aoi_ring():
    return _aoi().get("aoi_polygon", [])


def in_corridor_or_approach(point) -> bool:
    line, buf_nm = _corridor()
    if line and dist_to_polyline_m(point, line) <= buf_nm * 1852.0:
        return True
    ring = _aoi_ring()
    return bool(ring) and point_in_ring(point, [p[:2] for p in ring])


def _window_fixes(messages: list[AisMessage], at: datetime, minutes: float) -> list[Fix]:
    lo = at - timedelta(minutes=minutes)
    return [m.to_fix() for m in messages if m.has_position and lo <= m.received_at <= at]


def run_pipeline(vessels: list[VesselInput], at: datetime,
                 interference: InterferenceLayer | None = None, *, on_land=None,
                 manifest: Manifest | None = None) -> list[PipelineResult]:
    t = thresholds()
    win = t.pis.window_min
    interference = interference or InterferenceLayer()
    manifest = manifest if manifest is not None else _safe_manifest()

    for v in vessels:
        fx = _window_fixes(v.messages, at, win)
        if fx:
            interference.ingest(fx[-1].lonlat, at, derived_ais_index(fx), "derived_ais", sample_count=len(fx))

    pis_by: dict[int, float] = {}
    last_pos: dict[int, tuple[float, float]] = {}
    nfix_by: dict[int, int] = {}
    for v in vessels:
        fx = _window_fixes(v.messages, at, win)
        if not fx:
            continue
        st = v.static.ship_type if v.static else None
        pis_by[v.mmsi] = implausibility(fx, st, on_land).score
        last_pos[v.mmsi] = fx[-1].lonlat
        nfix_by[v.mmsi] = len(fx)

    env = Environment(
        p_reception_at=lambda pt: None,
        co_silent_count=lambda pt, when: 0,
        local_density=lambda pt, when: sum(1 for p in last_pos.values()
                                           if _within_nm(pt, p, 10)),
        in_corridor_or_approach=in_corridor_or_approach,
        is_manifested=lambda mmsi, when: manifest.active_for(mmsi, when) is not None,
    )

    results: list[PipelineResult] = []
    for v in vessels:
        fx = _window_fixes(v.messages, at, win)
        refs = [m.msg_id for m in v.messages if m.msg_id and m.has_position][-8:]
        identity = validate_identity(v.mmsi, v.static.imo if v.static else None)

        if len(fx) < 2:
            results.append(PipelineResult(
                v.mmsi, discriminate(v.mmsi, observability=Observability.BLIND,
                                     pis=implausibility(fx, None, on_land), identity=identity),
                0.0, "NEUTRAL", "INSUFFICIENT_PEERS", 0.0, None, refs))
            continue

        st = v.static.ship_type if v.static else None
        pis = implausibility(fx, st, on_land)
        jump = any(is_infeasible(a, b, st, t.pis.max_speed_margin) for a, b in zip(fx, fx[1:]))
        char = character(fx, infeasible_jump_present=jump)
        intf = interference.interference_at(fx[-1].lonlat, at)

        peers = [Peer(o.mmsi, last_pos[o.mmsi], pis_by[o.mmsi], nfix_by[o.mmsi], o.operator_key, o.flag)
                 for o in vessels if o.mmsi != v.mmsi and o.mmsi in last_pos]
        nb = neighborhood_verdict(fx[-1].lonlat, v.operator_key, v.flag, peers,
                                  intf.index if intf.confidence > 0 else 0.0)

        tr = build_track(v.mmsi, [m for m in v.messages if m.received_at <= at], v.static)
        gap = next((g for g in classify_gaps(tr, env, identity_valid=identity.mmsi_valid, now=at)), None)

        obs = Observability.FULL
        if v.camera is None and intf.confidence == 0:
            obs = Observability.DEGRADED

        res = discriminate(v.mmsi, observability=obs, pis=pis, identity=identity, character=char,
                           neighborhood=nb, interference=intf if intf.confidence > 0 else None,
                           camera=v.camera, gap=gap,
                           prior_clean_history_30d=v.prior_clean_history_30d, source_refs=tuple(refs))
        results.append(PipelineResult(v.mmsi, res, pis.score, char.klass.value, nb.klass.value,
                                      intf.index if intf.confidence > 0 else 0.0,
                                      gap.classification.value if gap else None, refs))
    return results


def _within_nm(a, b, nm) -> bool:
    from .geo import haversine_m
    return haversine_m(a, b) <= nm * 1852.0


def _safe_manifest() -> Manifest:
    try:
        return Manifest()
    except Exception:
        return Manifest([])
