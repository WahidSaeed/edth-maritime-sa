"""Messages -> Track, and gap detection driving the §5 classifier.

Derived, fully rebuildable from ais_message (P5). `build_config_hash` binds the
thresholds file so a rebuild is reproducible.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from ..config import file_sha256, thresholds
from ..models import AisMessage, Track, VesselStatic
from .gaps import GapContext, PendingGap, classify, open_gap


def expected_interval_s(nav_status: int | None, is_class_b: bool) -> float:
    t = thresholds().gap
    if is_class_b:
        return t.class_b_interval_s
    if nav_status in (1, 5):
        return t.class_a_anchored_interval_s
    return t.class_a_underway_interval_s


def build_track(mmsi: int, messages: list[AisMessage], static: VesselStatic | None = None) -> Track:
    pos = sorted((m for m in messages if m.has_position), key=lambda m: m.received_at)
    return Track(mmsi=mmsi, fixes=[m.to_fix() for m in pos], static=static,
                 build_config_hash=file_sha256("thresholds.yaml"))


def detect_gaps(track: Track, *, now: datetime | None = None) -> list[PendingGap]:
    t = thresholds().gap
    out: list[PendingGap] = []
    for a, b in zip(track.fixes, track.fixes[1:]):
        dt = (b.t - a.t).total_seconds()
        exp = expected_interval_s(a.nav_status, is_class_b=False)
        if dt > exp * t.k_multiplier and dt >= t.min_duration_s:
            out.append(open_gap(track.mmsi, a.t, b.t, a.lonlat, b.lonlat))
    if track.fixes and now is not None:
        last = track.fixes[-1]
        tail = (now - last.t).total_seconds()
        exp = expected_interval_s(last.nav_status, is_class_b=False)
        if tail > exp * t.k_multiplier and tail >= t.min_duration_s:
            out.append(open_gap(track.mmsi, last.t, None, last.lonlat, None))
    return out


@dataclass
class Environment:
    """Injected context so the classifier stays pure (§5)."""
    p_reception_at: Callable
    co_silent_count: Callable
    local_density: Callable
    in_corridor_or_approach: Callable
    is_manifested: Callable = lambda mmsi, at: False
    prior_similar_gaps_7d: Callable = lambda mmsi, dur: 0
    prior_indicators_ever: Callable = lambda mmsi: 0

    def context_for(self, g: PendingGap, static, last_nav, identity_valid: bool) -> GapContext:
        return GapContext(
            static=static, last_nav_status=last_nav,
            p_reception_at_last=self.p_reception_at(g.last_position),
            co_silent_vessels=self.co_silent_count(g.last_position, g.gap_start),
            local_density_10nm=self.local_density(g.last_position, g.gap_start),
            starts_in_corridor_or_approach=self.in_corridor_or_approach(g.last_position),
            identity_structurally_valid=identity_valid,
            manifested=self.is_manifested(g.mmsi, g.gap_start),
            prior_similar_gaps_7d=self.prior_similar_gaps_7d(g.mmsi, g.duration_s),
            prior_indicators_ever=self.prior_indicators_ever(g.mmsi),
        )


def classify_gaps(track: Track, env: Environment, *, identity_valid: bool = True,
                  now: datetime | None = None):
    last_nav = track.fixes[-1].nav_status if track.fixes else None
    for pg in detect_gaps(track, now=now):
        yield classify(pg, env.context_for(pg, track.static, last_nav, identity_valid))
