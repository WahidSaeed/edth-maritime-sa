"""In-memory domain types. DB rows (§4.1 DDL) map onto these."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .enums import GapClass


@dataclass(frozen=True)
class Fix:
    t: datetime
    lon: float
    lat: float
    sog_kn: float | None = None
    cog_deg: float | None = None
    heading_deg: float | None = None
    rot: float | None = None
    nav_status: int | None = None
    position_accuracy: bool | None = None
    msg_id: str | None = None

    @property
    def lonlat(self) -> tuple[float, float]:
        return (self.lon, self.lat)


@dataclass(frozen=True)
class AisMessage:
    received_at: datetime
    mmsi: int
    msg_type: int
    reported_at: datetime | None = None
    lon: float | None = None
    lat: float | None = None
    sog_kn: float | None = None
    cog_deg: float | None = None
    heading_deg: int | None = None
    rot: float | None = None
    nav_status: int | None = None
    position_accuracy: bool | None = None
    source: str = "unknown"
    msg_id: str | None = None
    raw: dict = field(default_factory=dict)

    @property
    def has_position(self) -> bool:
        return self.lon is not None and self.lat is not None

    def to_fix(self) -> "Fix":
        return Fix(self.received_at, self.lon, self.lat, self.sog_kn, self.cog_deg,
                   self.heading_deg, self.rot, self.nav_status, self.position_accuracy, self.msg_id)


@dataclass(frozen=True)
class VesselStatic:
    mmsi: int
    imo: int | None = None
    name: str | None = None
    call_sign: str | None = None
    ship_type: int | None = None
    dim_bow: int | None = None
    dim_stern: int | None = None
    dim_port: int | None = None
    dim_starboard: int | None = None
    destination: str | None = None

    @property
    def loa_m(self) -> float | None:
        if self.dim_bow is None or self.dim_stern is None:
            return None
        return float(self.dim_bow + self.dim_stern)


@dataclass(frozen=True)
class ManifestEntry:
    """A row of the synthetic transit_manifest (§4.1). provenance always synthetic."""
    mmsi: int
    vessel_name: str | None
    declared_from: datetime
    declared_until: datetime
    corridor_id: str
    direction: str          # INBOUND | OUTBOUND
    port: str | None
    provenance: str = "synthetic:uspa_public"

    def covers(self, at: datetime) -> bool:
        return self.declared_from <= at <= self.declared_until


@dataclass
class Track:
    mmsi: int
    fixes: list[Fix]
    static: VesselStatic | None = None
    build_config_hash: str = ""

    @property
    def started_at(self) -> datetime:
        return self.fixes[0].t

    @property
    def ended_at(self) -> datetime:
        return self.fixes[-1].t

    def window(self, at: datetime, minutes: float) -> list[Fix]:
        lo = at - timedelta(minutes=minutes)
        return [f for f in self.fixes if lo <= f.t <= at]


@dataclass(frozen=True)
class Gap:
    mmsi: int
    gap_start: datetime
    gap_end: datetime | None
    duration_s: int | None
    last_position: tuple[float, float]
    reappear_position: tuple[float, float] | None
    implied_speed_kn: float | None
    classification: GapClass
    confidence: float
    rationale: dict = field(default_factory=dict)


@dataclass(frozen=True)
class InterferenceState:
    index: float          # 0..1 — never 0.0 for missing data (P4)
    sources: tuple[str, ...]
    confidence: float     # 0 -> caller routes to ABSTAIN
    at_cell: str | None = None
