"""Offline identity validation for AIS/vessel records.

Build plan Section 3.4: "Offline: IMO check-digit algorithm, MMSI MID table,
reserved-range table. Free, instant, catches fabricated identities with no
external call." These checks are jamming-immune (tech doc causal table): a
GNSS denial environment cannot make an MMSI structurally invalid or an IMO
check digit wrong, so a failure here keeps full weight even inside a
denial zone.
"""

from __future__ import annotations

from dataclasses import dataclass

# A deliberately small MID (Maritime Identification Digits) table covering the
# flags that actually appear in the Greater Odesa AOI and its shadow fleet.
# Not exhaustive; the validity range check below is the safety net.
MID_TABLE: dict[int, str] = {
    272: "Ukraine",
    273: "Russia",
    264: "Romania",
    207: "Bulgaria",
    271: "Turkey",
    213: "Georgia",
    214: "Moldova",
    257: "Norway",
    219: "Denmark",
    211: "Germany",
    248: "Malta",
    249: "Malta",
    215: "Malta",
    256: "Malta",
    209: "Cyprus",
    210: "Cyprus",
    212: "Cyprus",
    351: "Panama",
    352: "Panama",
    353: "Panama",
    354: "Panama",
    355: "Panama",
    356: "Panama",
    357: "Panama",
    370: "Panama",
    371: "Panama",
    372: "Panama",
    373: "Panama",
    636: "Liberia",
    637: "Liberia",
    538: "Marshall Islands",
    477: "Hong Kong",
    412: "China",
    563: "Singapore",
    564: "Singapore",
    565: "Singapore",
    566: "Singapore",
    341: "St Kitts and Nevis",
    511: "Palau",
    667: "Sierra Leone",
    620: "Comoros",
    677: "Tanzania",
    613: "Cameroon",
    375: "St Vincent and the Grenadines",
    376: "St Vincent and the Grenadines",
    377: "St Vincent and the Grenadines",
}

# ITU MID validity range for ship-station identities.
_MID_MIN, _MID_MAX = 201, 775


@dataclass(frozen=True, slots=True)
class IdentityFinding:
    field: str
    ok: bool
    detail: str
    jam_immune: bool = True


def imo_check_digit_ok(imo: int | str) -> IdentityFinding:
    """Validate a 7-digit IMO number by its trailing check digit.

    Weighted sum of the first six digits (weights 7..2), taken mod 10, must
    equal the seventh digit.
    """

    s = str(imo).strip().upper().removeprefix("IMO").strip()
    if not s.isdigit() or len(s) != 7:
        return IdentityFinding("imo", False, f"not a 7-digit number: {imo!r}")
    digits = [int(c) for c in s]
    checksum = sum(d * w for d, w in zip(digits[:6], range(7, 1, -1))) % 10
    ok = checksum == digits[6]
    return IdentityFinding(
        "imo", ok, "check digit valid" if ok else f"check digit {digits[6]} != expected {checksum}"
    )


def classify_mmsi(mmsi: int | str) -> str:
    """Return the MMSI category from its reserved-range prefix."""

    s = str(mmsi).strip()
    if not s.isdigit() or len(s) != 9:
        return "invalid"
    if s.startswith("00"):
        return "coast_station"
    if s.startswith("0"):
        return "group"
    if s.startswith("111"):
        return "sar_aircraft"
    if s.startswith("99"):
        return "aid_to_navigation"
    if s.startswith("98"):
        return "craft_associated_with_parent"
    if s.startswith("970"):
        return "sar_transponder"
    if s.startswith("972"):
        return "man_overboard"
    if s.startswith("974"):
        return "epirb_ais"
    if s[0] in "23456789":
        return "ship"
    return "invalid"


def mmsi_structure_ok(mmsi: int | str) -> IdentityFinding:
    """Structural validity of a ship-station MMSI, plus MID plausibility."""

    s = str(mmsi).strip()
    if not s.isdigit() or len(s) != 9:
        return IdentityFinding("mmsi", False, f"not a 9-digit number: {mmsi!r}")
    category = classify_mmsi(s)
    if category != "ship":
        return IdentityFinding("mmsi", False, f"not a ship-station MMSI (looks like {category})")
    mid = int(s[:3])
    if not _MID_MIN <= mid <= _MID_MAX:
        return IdentityFinding("mmsi", False, f"MID {mid} outside assigned range {_MID_MIN}-{_MID_MAX}")
    known = MID_TABLE.get(mid)
    detail = f"MID {mid} = {known}" if known else f"MID {mid} in valid range (flag not in local table)"
    return IdentityFinding("mmsi", True, detail)


def mmsi_flag(mmsi: int | str) -> str | None:
    s = str(mmsi).strip()
    if not (s.isdigit() and len(s) == 9):
        return None
    return MID_TABLE.get(int(s[:3]))


def check_identity(mmsi: int | str, imo: int | str | None) -> list[IdentityFinding]:
    """Run all offline identity checks; caller turns failures into ledger terms."""

    findings = [mmsi_structure_ok(mmsi)]
    if imo is not None and str(imo).strip() not in ("", "0"):
        findings.append(imo_check_digit_ok(imo))
    return findings
