"""Geofences: the declared corridor, mine danger areas, NAVTEX boxes, ports.

Build plan Section 3.3: "Parse NAVTEX text into geofences. Underrated, free,
and directly operational." Section 4D ranks "manifested merchant deviating
from the declared corridor, especially toward a charted mine danger area or a
NAVTEX-warned box" as the second most important behaviour in this AOI.

The corridor is a polyline with a half-width; everything else is a polygon.
NAVTEX-derived zones carry the warning text and an in-force time window so
the forensic package can state "NAVTEX warnings in force" precisely.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .geodesy import LatLon, distance_to_polyline_m, m_to_nm, nm_to_m, point_in_polygon


class ZoneKind(str, Enum):
    MINE_DANGER = "mine_danger"
    NAVTEX_WARNING = "navtex_warning"
    RESTRICTED = "restricted"
    ANCHORAGE = "anchorage"
    PORT_APPROACH = "port_approach"
    PLATFORM_EXCLUSION = "platform_exclusion"
    OCCUPIED_PORT = "occupied_port"


@dataclass(frozen=True, slots=True)
class Corridor:
    """The declared transit route as a buffered polyline."""

    corridor_id: str
    centreline: tuple[LatLon, ...]
    half_width_nm: float

    def deviation_nm(self, p: LatLon) -> float:
        """Cross-corridor distance beyond the buffer (0 inside, >0 outside)."""

        d_m, _ = distance_to_polyline_m(p, list(self.centreline))
        return max(0.0, m_to_nm(d_m) - self.half_width_nm)

    def contains(self, p: LatLon) -> bool:
        return self.deviation_nm(p) <= 0.0


@dataclass(frozen=True, slots=True)
class Zone:
    zone_id: str
    kind: ZoneKind
    polygon: tuple[LatLon, ...]
    name: str = ""
    text: str = ""                    # NAVTEX / warning text, verbatim
    in_force_from: float | None = None
    in_force_to: float | None = None
    source: str = ""

    def contains(self, p: LatLon, t: float | None = None) -> bool:
        if not point_in_polygon(p, list(self.polygon)):
            return False
        if t is None:
            return True
        if self.in_force_from is not None and t < self.in_force_from:
            return False
        if self.in_force_to is not None and t > self.in_force_to:
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "zone_id": self.zone_id,
            "kind": self.kind.value,
            "name": self.name,
            "text": self.text,
            "in_force_from": self.in_force_from,
            "in_force_to": self.in_force_to,
            "source": self.source,
            "polygon": [[p.lat, p.lon] for p in self.polygon],
        }


def circle_polygon(centre: LatLon, radius_nm: float, n: int = 24) -> tuple[LatLon, ...]:
    """Approximate a circular zone with an n-gon (anchorages, exclusion zones)."""

    from .geodesy import destination

    r_m = nm_to_m(radius_nm)
    return tuple(destination(centre, 360.0 * k / n, r_m) for k in range(n))


@dataclass(slots=True)
class GeofenceSet:
    """All geofences for one AOI, with the query helpers the detectors need."""

    corridors: list[Corridor] = field(default_factory=list)
    zones: list[Zone] = field(default_factory=list)

    def corridor(self, corridor_id: str) -> Corridor | None:
        return next((c for c in self.corridors if c.corridor_id == corridor_id), None)

    def zones_containing(self, p: LatLon, t: float | None = None, kind: ZoneKind | None = None) -> list[Zone]:
        return [
            z
            for z in self.zones
            if (kind is None or z.kind is kind) and z.contains(p, t)
        ]

    def nearest_zone(self, p: LatLon, kind: ZoneKind) -> tuple[Zone, float] | None:
        """Nearest zone of a kind and the range in nm to its boundary polyline."""

        best: tuple[Zone, float] | None = None
        for z in self.zones:
            if z.kind is not kind:
                continue
            ring = list(z.polygon) + [z.polygon[0]]
            d_m, _ = distance_to_polyline_m(p, ring)
            d_nm = 0.0 if point_in_polygon(p, list(z.polygon)) else m_to_nm(d_m)
            if best is None or d_nm < best[1]:
                best = (z, d_nm)
        return best

    def navtex_in_force(self, t: float) -> list[Zone]:
        """Broadcast warnings applying at ``t``, whatever hazard they describe.

        Keyed on carrying verbatim broadcast ``text``, not on ``kind``. A
        "MINING OPERATIONS IN PROGRESS" warning is classified MINE_DANGER so it
        draws as a hazard, but it is still a navigational warning in force --
        and it is the one an underwriter or prosecutor most needs to see, since
        it establishes what the master was told. Filtering on
        ``kind is NAVTEX_WARNING`` silently dropped exactly those from the
        forensic package. Hand-placed zones (anchorages, port approaches) carry
        no broadcast text and stay out.
        """
        out = []
        for z in self.zones:
            if not (z.kind is ZoneKind.NAVTEX_WARNING or z.text):
                continue
            if z.in_force_from is not None and t < z.in_force_from:
                continue
            if z.in_force_to is not None and t > z.in_force_to:
                continue
            out.append(z)
        return out
