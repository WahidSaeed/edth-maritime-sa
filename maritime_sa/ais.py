"""AIS message models and the GNSS-trouble semantics of the UTC-second field.

We do not decode NMEA/AIVDM here (``pyais`` does that in the real ingest
worker). This module is the normalised shape the rest of the pipeline
consumes, plus the ITU semantics that let a jammed transponder *confess* its
own GNSS trouble (tech doc: "a first-party confession of GNSS trouble, and a
spoofer has no reason to set them") and the message-5 ship-and-cargo type
code that says what kind of hull is claiming to be there.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .geodesy import LatLon


class EpfsStatus(str, Enum):
    NORMAL = "normal"
    UNAVAILABLE = "unavailable"          # UTC second == 60
    MANUAL = "manual"                    # UTC second == 61
    DEAD_RECKONING = "dead_reckoning"    # UTC second == 62
    INOPERATIVE = "inoperative"          # UTC second == 63


def epfs_status(utc_second: int | None) -> EpfsStatus:
    """Map the AIS message 1/2/3 UTC-second field to EPFS state."""

    mapping = {
        60: EpfsStatus.UNAVAILABLE,
        61: EpfsStatus.MANUAL,
        62: EpfsStatus.DEAD_RECKONING,
        63: EpfsStatus.INOPERATIVE,
    }
    if utc_second is None:
        return EpfsStatus.NORMAL
    return mapping.get(int(utc_second), EpfsStatus.NORMAL)


def confesses_gnss_trouble(utc_second: int | None, position_accuracy: bool | None) -> bool:
    """True when the transponder itself is signalling degraded positioning.

    Either the UTC-second field is 60..63, or the position-accuracy bit is low
    (>10 m / non-DGPS). This is exculpatory *for jamming-caused indicators
    only* — see :mod:`maritime_sa.spoofing`.
    """

    if utc_second is not None and int(utc_second) >= 60:
        return True
    if position_accuracy is False:
        return True
    return False


class VesselClass(str, Enum):
    """Coarse vessel class, from the AIS message-5 ship-and-cargo type code.

    ITU-R M.1371 encodes type as two digits: the first is the broad category,
    the second the cargo/hazard subdivision. The subdivision matters for
    port-state work but not for us, so this collapses to the categories that
    actually change how a contact should be read and drawn.
    """

    CARGO = "cargo"
    TANKER = "tanker"
    PASSENGER = "passenger"
    FISHING = "fishing"
    TUG = "tug"                # towing, tug, port tender, pilot
    HIGH_SPEED = "high_speed"  # WIG and high-speed craft
    SPECIAL = "special"        # military, law enforcement, SAR, dredging, diving
    PLEASURE = "pleasure"      # sailing and pleasure craft
    OTHER = "other"            # reported, but not a category we separate
    UNKNOWN = "unknown"        # never reported one


# Nominal length by class, for hulls that report a type but no dimensions.
# Deliberately absent for UNKNOWN: a hull that told us nothing gets no
# invented size, the same way an unobserved interference cell gets no
# invented value.
NOMINAL_LOA_M: dict[VesselClass, float] = {
    VesselClass.CARGO: 150.0,
    VesselClass.TANKER: 180.0,
    VesselClass.PASSENGER: 100.0,
    VesselClass.FISHING: 25.0,
    VesselClass.TUG: 30.0,
    VesselClass.HIGH_SPEED: 40.0,
    VesselClass.SPECIAL: 50.0,
    VesselClass.PLEASURE: 15.0,
    VesselClass.OTHER: 60.0,
}


def classify_ship_type(code: int | None) -> VesselClass:
    """Map an AIS ship-and-cargo type code to a :class:`VesselClass`."""

    if code is None:
        return VesselClass.UNKNOWN
    try:
        code = int(code)
    except (TypeError, ValueError):
        return VesselClass.UNKNOWN
    if not 1 <= code <= 99:
        return VesselClass.UNKNOWN      # 0 and out-of-range mean "not available"

    tens = code // 10
    if tens == 3:
        return {
            30: VesselClass.FISHING,
            31: VesselClass.TUG,
            32: VesselClass.TUG,
            33: VesselClass.SPECIAL,    # dredging
            34: VesselClass.SPECIAL,    # diving
            35: VesselClass.SPECIAL,    # military
            36: VesselClass.PLEASURE,   # sailing
            37: VesselClass.PLEASURE,
        }.get(code, VesselClass.OTHER)
    if tens in (2, 4):
        return VesselClass.HIGH_SPEED   # 20-29 WIG, 40-49 high-speed craft
    if tens == 5:
        return {
            50: VesselClass.TUG,        # pilot vessel
            51: VesselClass.SPECIAL,    # search and rescue
            52: VesselClass.TUG,
            53: VesselClass.TUG,        # port tender
            54: VesselClass.SPECIAL,    # anti-pollution
            55: VesselClass.SPECIAL,    # law enforcement
            58: VesselClass.SPECIAL,    # medical transport
        }.get(code, VesselClass.SPECIAL)
    if tens == 6:
        return VesselClass.PASSENGER
    if tens == 7:
        return VesselClass.CARGO
    if tens == 8:
        return VesselClass.TANKER
    return VesselClass.OTHER            # 9x "other type"


@dataclass(frozen=True, slots=True)
class AisPositionReport:
    """A normalised class-A position report (message type 1/2/3)."""

    mmsi: int
    t: float                      # epoch seconds, UTC
    lat: float
    lon: float
    sog_kn: float | None = None   # reported speed over ground
    cog_deg: float | None = None  # reported course over ground
    heading_deg: float | None = None
    rot_deg_min: float | None = None
    nav_status: int | None = None
    utc_second: int | None = None
    position_accuracy: bool | None = None  # True = high (<10 m / DGPS)
    raim: bool | None = None
    receiver_id: str | None = None         # which terrestrial receiver heard it
    raw_ref: str | None = None             # id back into the raw message store

    @property
    def pos(self) -> LatLon:
        return LatLon(self.lat, self.lon)

    @property
    def epfs(self) -> EpfsStatus:
        return epfs_status(self.utc_second)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mmsi": self.mmsi,
            "t": self.t,
            "lat": self.lat,
            "lon": self.lon,
            "sog_kn": self.sog_kn,
            "cog_deg": self.cog_deg,
            "heading_deg": self.heading_deg,
            "rot_deg_min": self.rot_deg_min,
            "nav_status": self.nav_status,
            "utc_second": self.utc_second,
            "position_accuracy": self.position_accuracy,
            "raim": self.raim,
            "receiver_id": self.receiver_id,
            "raw_ref": self.raw_ref,
            "epfs": self.epfs.value,
        }


@dataclass(frozen=True, slots=True)
class AisStaticReport:
    """A normalised static & voyage report (message type 5)."""

    mmsi: int
    t: float
    imo: int | None = None
    name: str | None = None
    callsign: str | None = None
    ship_type: int | None = None
    to_bow_m: float | None = None
    to_stern_m: float | None = None
    to_port_m: float | None = None
    to_starboard_m: float | None = None
    destination: str | None = None
    draught_m: float | None = None

    @property
    def loa_m(self) -> float | None:
        if self.to_bow_m is None or self.to_stern_m is None:
            return None
        return self.to_bow_m + self.to_stern_m

    @property
    def beam_m(self) -> float | None:
        if self.to_port_m is None or self.to_starboard_m is None:
            return None
        return self.to_port_m + self.to_starboard_m

    @property
    def vessel_class(self) -> VesselClass:
        return classify_ship_type(self.ship_type)


@dataclass(slots=True)
class AisFeed:
    """A batch of normalised AIS as it arrives from the ingest worker."""

    positions: list[AisPositionReport] = field(default_factory=list)
    statics: list[AisStaticReport] = field(default_factory=list)

    def by_mmsi(self) -> dict[int, list[AisPositionReport]]:
        out: dict[int, list[AisPositionReport]] = {}
        for p in self.positions:
            out.setdefault(p.mmsi, []).append(p)
        for series in out.values():
            series.sort(key=lambda r: r.t)
        return out

    def static_by_mmsi(self) -> dict[int, AisStaticReport]:
        latest: dict[int, AisStaticReport] = {}
        for s in sorted(self.statics, key=lambda r: r.t):
            latest[s.mmsi] = s
        return latest
