"""APP-6D symbology for a maritime contact.

The console draws its own hull icons (``frontend/src/lib/shipIcons.ts``); this
module is for the *escalation* path -- the evidence card and anything built off
it -- where the receiving watch floor works in NATO Joint Military Symbology.

Four things come out of here, matching how APP-6D / MIL-STD-2525D actually
decomposes a symbol:

* :func:`sidc` -- the 20-digit Symbol Identification Code. Digit positions and
  the sea-surface (symbol set 30) entity codes are taken verbatim from the
  Joint Military Symbology XML (JMSML), the machine-readable form of the
  standard -- not guessed. See ``_ENTITY``.
* :func:`standard_identity` -- SIDC digit 4, the system's *assessment* and
  nothing else. It never exceeds ``SUSPECT``: ``HOSTILE`` asserts intent, which
  the project forbids. Cooperative + nothing against it -> ``NEUTRAL``;
  un-associated -> ``UNKNOWN``; bearing-only / no identity at all ->
  ``PENDING``; on the dispatch queue -> ``SUSPECT`` ("contact of concern",
  an assessment, not a firing designation). A fused track takes a ``PENDING``
  frame, as the standard requires.
* :func:`amplifiers` -- the display amplifier fields (T, V, W, Y, Z, Q, H, J)
  that ring the symbol on a real APP-6D display, filled from AIS.
* :func:`symbol_svg` -- the affiliation frame (circle / square / quatrefoil,
  solid or dashed) in the APP-6D colour for that identity, with the amplifier
  text placed around it.

:func:`describe` bundles all of it for the API and the console.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .ais import VesselClass

if TYPE_CHECKING:
    from .contacts import Contact

# ---------------------------------------------------------------------------
# SIDC digit 4 -- standard identity
# ---------------------------------------------------------------------------
PENDING = "0"
UNKNOWN = "1"
ASSUMED_FRIEND = "2"
FRIEND = "3"
NEUTRAL = "4"
SUSPECT = "5"
HOSTILE = "6"  # never emitted -- listed for completeness only

_IDENTITY_LABEL = {
    PENDING: "PENDING",
    UNKNOWN: "UNKNOWN",
    NEUTRAL: "NEUTRAL",
    SUSPECT: "SUSPECT",
}

# ---------------------------------------------------------------------------
# SIDC digits 5-6 symbol set, 11-16 entity -- sea surface (symbol set 30).
# Codes and labels from JMSML jmsml_D_Sea_Surface.xml (APP-6D / 2525D).
# entity(2) + entity type(2) + entity subtype(2).
# ---------------------------------------------------------------------------
SYMBOL_SET_SEA_SURFACE = "30"
_SEA_SURFACE_UNSPEC = "000000"
_FUSED_TRACK = "160000"

_ENTITY: dict[VesselClass, tuple[str, str]] = {
    VesselClass.CARGO: ("140101", "Civilian merchant ship, cargo"),
    VesselClass.TANKER: ("140109", "Civilian merchant ship, oiler/tanker"),
    VesselClass.PASSENGER: ("140110", "Civilian merchant ship, passenger"),
    VesselClass.FISHING: ("140200", "Civilian fishing vessel"),
    VesselClass.TUG: ("140111", "Civilian merchant ship, tug"),
    VesselClass.HIGH_SPEED: ("140100", "Civilian merchant ship"),
    VesselClass.SPECIAL: ("140300", "Civilian law-enforcement vessel"),
    VesselClass.PLEASURE: ("140400", "Civilian leisure craft, sailing"),
    VesselClass.OTHER: ("140000", "Civilian sea-surface track"),
    VesselClass.UNKNOWN: (_SEA_SURFACE_UNSPEC, "Sea-surface track, unspecified"),
}

# APP-6D affiliation frame colours (light fill variants, Table in §5).
_FRAME_COLOUR = {
    PENDING: "#FFFF80",
    UNKNOWN: "#FFFF80",
    NEUTRAL: "#AAFFAA",
    SUSPECT: "#FF8080",
}
_FRAME_STROKE = {
    PENDING: "#FFD800",
    UNKNOWN: "#FFD800",
    NEUTRAL: "#00A651",
    SUSPECT: "#FF0000",
}
# Pending and suspect frames are dashed ("assumed" identities); confirmed
# unknown / neutral are solid.
_DASHED = {PENDING, SUSPECT}


def _is_fused(contact: "Contact") -> bool:
    return getattr(contact.kind, "value", contact.kind) == "fused"


def standard_identity(contact: "Contact", queued: bool = False) -> str:
    """SIDC digit 4. Capped at SUSPECT -- see the module docstring."""

    if _is_fused(contact):
        return PENDING
    if queued:
        return SUSPECT
    if contact.is_cooperative:
        return NEUTRAL
    has_identity = contact.mmsi is not None or contact.associated_ais
    if has_identity or contact.last_pos is not None:
        return UNKNOWN
    return PENDING  # bearing-only, no identity at all


def _entity(contact: "Contact") -> tuple[str, str]:
    if _is_fused(contact):
        return _FUSED_TRACK, "Fused track (sea surface)"
    return _ENTITY.get(contact.vessel_class, (_SEA_SURFACE_UNSPEC, "Sea-surface track, unspecified"))


def sidc(contact: "Contact", queued: bool = False) -> str:
    """20-digit APP-6D Symbol Identification Code.

    positions: 1-2 version(10) | 3 context(0 reality) | 4 standard identity |
    5-6 symbol set(30) | 7 status(0 present) | 8 HQ/TF/dummy(0) |
    9-10 amplifier(00) | 11-16 entity | 17-20 modifiers(0000).
    """

    ident = standard_identity(contact, queued)
    entity, _ = _entity(contact)
    return "10" "0" + ident + SYMBOL_SET_SEA_SURFACE + "0" "0" "00" + entity + "0000"


def designator(contact: "Contact", queued: bool = False) -> str:
    """Plain-language APP-6D designator: identity + sea-surface entity."""

    ident = standard_identity(contact, queued)
    _, label = _entity(contact)
    return f"{_IDENTITY_LABEL[ident]} -- {label}"


# ---------------------------------------------------------------------------
# display amplifiers (the text fields that ring the symbol)
# ---------------------------------------------------------------------------

def amplifiers(contact: "Contact", queued: bool = False) -> list[dict[str, str]]:
    """APP-6D display amplifier fields, filled from AIS. Ordered for reading."""

    out: list[dict[str, str]] = []

    def add(field: str, name: str, value: str | None) -> None:
        if value:
            out.append({"field": field, "name": name, "value": value})

    add("T", "Unique designation", contact.name)
    ident_bits = []
    if contact.mmsi is not None:
        ident_bits.append(f"MMSI {contact.mmsi}")
    if contact.imo is not None:
        ident_bits.append(f"IMO {contact.imo}")
    add("T1", "Additional designation", "  ".join(ident_bits) or None)

    _, label = _entity(contact)
    add("V", "Equipment type", label)

    if contact.last_t:
        dtg = datetime.fromtimestamp(contact.last_t, tz=timezone.utc).strftime("%d%H%MZ %b%y").upper()
        add("W", "Date-time (as of)", dtg)

    if contact.last_pos is not None:
        add("Y", "Location", f"{contact.last_pos.lat:.4f} {contact.last_pos.lon:.4f}")
    if contact.last_sog_kn is not None:
        add("Z", "Speed", f"{contact.last_sog_kn:.1f} kn")
    if contact.last_cog_deg is not None:
        add("Q", "Direction of movement", f"{contact.last_cog_deg:.0f} deg")

    extra = []
    if contact.loa_m is not None:
        extra.append(f"LOA {contact.loa_m:.0f} m ({contact.loa_source})")
    static = contact.track.static if contact.track is not None else None
    if static is not None and static.destination:
        extra.append(f"dest {static.destination}")
    if static is not None and static.draught_m is not None:
        extra.append(f"draught {static.draught_m:.1f} m")
    add("H", "Additional information", " | ".join(extra) or None)

    # J -- Evaluation rating: source reliability / info credibility, APP-6D
    # style (letter A-F reliability, digit 1-6 credibility). We can only speak
    # to whether the identity is corroborated.
    if not _is_fused(contact):
        rating = "B2" if contact.is_cooperative else "F4"
        add("J", "Evaluation rating", rating)

    return out


# ---------------------------------------------------------------------------
# a drawn symbol -- affiliation frame + amplifier text
# ---------------------------------------------------------------------------

def symbol_svg(
    contact: "Contact", queued: bool = False, size: int = 160, amplifiers: bool = True
) -> str:
    """The APP-6D symbol as a standalone SVG string.

    Frame shape follows affiliation for the sea-surface dimension: neutral is a
    square, everything else is a quatrefoil (four lobes); pending and suspect
    frames are dashed. With ``amplifiers`` the fields T, V, Z, Q, W are placed
    around it; without, just the frame and the course leader (the console lists
    the amplifiers separately, so the embedded glyph stays uncluttered).
    """

    ident = standard_identity(contact, queued)
    fill = _FRAME_COLOUR[ident]
    stroke = _FRAME_STROKE[ident]
    dash = ' stroke-dasharray="6 4"' if ident in _DASHED else ""
    cx = cy = 80.0
    r = 34.0

    if ident == NEUTRAL:
        frame = (
            f'<rect x="{cx - r}" y="{cy - r}" width="{2 * r}" height="{2 * r}" '
            f'rx="3" fill="{fill}" stroke="{stroke}" stroke-width="3"{dash}/>'
        )
    else:
        lobe = r * 0.62
        off = r * 0.5
        circles = "".join(
            f'<circle cx="{cx + dx}" cy="{cy + dy}" r="{lobe}" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="3"{dash}/>'
            for dx, dy in ((0, -off), (off, 0), (0, off), (-off, 0))
        )
        frame = f'<g>{circles}<circle cx="{cx}" cy="{cy}" r="{lobe * 0.9}" fill="{fill}" stroke="none"/></g>'

    name = (contact.name or contact.contact_id)[:22]
    _, vlabel = _entity(contact)
    spd = "" if contact.last_sog_kn is None else f"{contact.last_sog_kn:.0f} kn"
    cog = "" if contact.last_cog_deg is None else f"{contact.last_cog_deg:.0f}°"
    when = ""
    if contact.last_t:
        when = datetime.fromtimestamp(contact.last_t, tz=timezone.utc).strftime("%d%H%MZ").upper()

    course_vec = ""
    if contact.last_cog_deg is not None:
        import math

        ang = math.radians(contact.last_cog_deg - 90)
        x2 = cx + math.cos(ang) * (r + 22)
        y2 = cy + math.sin(ang) * (r + 22)
        course_vec = (
            f'<line x1="{cx}" y1="{cy}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{stroke}" stroke-width="2"/>'
        )

    text = ""
    if amplifiers:
        text = (
            f'<text x="{cx + r + 6}" y="{cy - r + 4}" fill="#111">{_xml(name)}</text>'      # T
            f'<text x="{cx + r + 6}" y="{cy + 4}" fill="#111">{_xml(spd)}</text>'           # Z
            f'<text x="{cx + r + 6}" y="{cy + 12}" fill="#111">{_xml(cog)}</text>'          # Q
            f'<text x="{cx - r - 6}" y="{cy - r + 4}" fill="#111" text-anchor="end">{_xml(when)}</text>'  # W
            f'<text x="{cx}" y="{cy + r + 16}" fill="#111" text-anchor="middle">{_xml(vlabel[:26])}</text>'  # V
        )

    # Without the amplifier text the frame can fill the box; with it, leave
    # room on the sides for the labels.
    m = r + 24
    vb = f"0 0 {size} {size}" if amplifiers else f"{cx - m} {cy - m} {2 * m} {2 * m}"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" '
        f'font-family="monospace" font-size="9">'
        f"{course_vec}{frame}{text}"
        f"</svg>"
    )


def _xml(s: str) -> str:
    return (
        s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        .replace('"', "&quot;")
    )


# ---------------------------------------------------------------------------
# the bundle the API / console consume
# ---------------------------------------------------------------------------

def describe(contact: "Contact", queued: bool = False) -> dict[str, object]:
    ident = standard_identity(contact, queued)
    entity, label = _entity(contact)
    return {
        "sidc": sidc(contact, queued),
        "designator": designator(contact, queued),
        "standard_identity": _IDENTITY_LABEL[ident],
        "symbol_set": "sea surface (30)",
        "entity_code": entity,
        "entity_label": label,
        "amplifiers": amplifiers(contact, queued),
        "svg": symbol_svg(contact, queued, amplifiers=False),
    }
