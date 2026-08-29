"""The fused contact: the object the operator reasons about.

A contact carries whatever combination of sources associated to it -- an AIS
track, one or more EO/thermal tracks, a SAR hit -- plus the manifest match.
The build plan (Section 4B) prefers bearing-only association because it is
"the measurement you can actually trust", so a contact can exist with only a
bearing and no fix.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .ais import NOMINAL_LOA_M, VesselClass
from .eo import Camera, EoTrack
from .geodesy import LatLon
from .manifest import ManifestMatch
from .tracks import Track


class ContactKind(str, Enum):
    AIS_ONLY = "ais_only"
    EO_ONLY = "eo_only"
    SAR_ONLY = "sar_only"
    FUSED = "fused"


@dataclass(frozen=True, slots=True)
class SarHit:
    hit_id: str
    t: float
    pos: LatLon
    length_m: float | None
    confidence: float
    scene_id: str


@dataclass(slots=True)
class Contact:
    contact_id: str
    kind: ContactKind
    last_t: float
    last_pos: LatLon | None = None          # None => bearing-only
    last_sog_kn: float | None = None
    last_cog_deg: float | None = None
    mmsi: int | None = None
    imo: int | None = None
    name: str | None = None
    observed_loa_m: float | None = None
    track: Track | None = None
    eo_tracks: list[tuple[Camera, EoTrack]] = field(default_factory=list)
    sar_hits: list[SarHit] = field(default_factory=list)
    manifest: ManifestMatch | None = None
    associated_ais: bool = False            # did an AIS/manifest track claim it?
    night: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def is_manifested(self) -> bool:
        return self.manifest is not None

    @property
    def is_cooperative(self) -> bool:
        """On the declared manifest OR broadcasting an AIS identity we trust."""

        return self.is_manifested or self.associated_ais

    @property
    def visibility(self) -> float:
        if not self.eo_tracks:
            return 1.0
        return min(et.mean_visibility() for _, et in self.eo_tracks)

    @property
    def vessel_class(self) -> VesselClass:
        """What kind of hull this claims to be, from its AIS message 5.

        Identity evidence, so exactly as trustworthy as the rest of the
        static report -- an impostor picks its own type code. It says what to
        *draw*, never what to believe.
        """

        static = self.track.static if self.track is not None else None
        return static.vessel_class if static is not None else VesselClass.UNKNOWN

    @property
    def loa_m(self) -> float | None:
        """Best available length overall, in metres.

        Preference order, most to least trustworthy: measured by EO or SAR,
        then the hull's own AIS dimensions, then the declared manifest, then
        a nominal figure for the class. ``loa_source`` reports which one
        answered, because "observed 250 m against a declared 120 m" is a
        ledger term (:mod:`maritime_sa.detectors`), not a rounding detail.
        """

        return self._loa()[0]

    @property
    def loa_source(self) -> str | None:
        """Which of the four length sources ``loa_m`` actually used."""

        return self._loa()[1]

    def _loa(self) -> tuple[float | None, str | None]:
        if self.observed_loa_m is not None:
            return self.observed_loa_m, "observed"
        static = self.track.static if self.track is not None else None
        if static is not None and static.loa_m:
            return static.loa_m, "ais_static"
        if self.manifest is not None and self.manifest.transit.declared_loa_m:
            return self.manifest.transit.declared_loa_m, "manifest"
        nominal = NOMINAL_LOA_M.get(self.vessel_class)
        return (nominal, "nominal_for_class") if nominal is not None else (None, None)

    def bearings(self) -> list[tuple[float, float, str]]:
        out: list[tuple[float, float, str]] = []
        for cam, et in self.eo_tracks:
            for t, b in et.bearings(cam):
                out.append((t, b, cam.camera_id))
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "contact_id": self.contact_id,
            "kind": self.kind.value,
            "last_t": self.last_t,
            "last_pos": None if self.last_pos is None else [self.last_pos.lat, self.last_pos.lon],
            "last_sog_kn": self.last_sog_kn,
            "last_cog_deg": self.last_cog_deg,
            "mmsi": self.mmsi,
            "imo": self.imo,
            "name": self.name,
            "observed_loa_m": self.observed_loa_m,
            "vessel_class": self.vessel_class.value,
            "loa_m": self.loa_m,
            "loa_source": self.loa_source,
            "is_manifested": self.is_manifested,
            "is_cooperative": self.is_cooperative,
            "associated_ais": self.associated_ais,
            "night": self.night,
            "visibility": round(self.visibility, 2),
            "manifest": None if self.manifest is None else self.manifest.to_dict(),
            "n_unexplained_gaps": 0 if self.track is None else len(self.track.unexplained_gaps()),
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class ProtectedAsset:
    """Something whose loss is irreversible: an anchored merchant, a berth, a platform."""

    asset_id: str
    kind: str                # "anchored_merchant" | "berth" | "platform" | "port_gate"
    pos: LatLon
    crew: int = 0
    laden: bool = False
    name: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "kind": self.kind,
            "pos": [self.pos.lat, self.pos.lon],
            "crew": self.crew,
            "laden": self.laden,
            "name": self.name,
        }
