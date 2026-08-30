"""MMSI / IMO structural validation (§6.5). Pure functions, no I/O."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..geo import haversine_m

_VALID_MID_LO, _VALID_MID_HI = 200, 799   # ITU: first 3 digits of a ship MMSI


@dataclass(frozen=True)
class IdentityResult:
    clean: bool
    mmsi_valid: bool
    imo_valid: bool | None
    churn_count: int
    duplicate: bool
    reasons: tuple[str, ...] = ()
    computed_from: dict = field(default_factory=dict)


def mmsi_structural(mmsi: int) -> tuple[bool, str]:
    s = str(mmsi)
    if len(s) != 9 or not s.isdigit():
        return False, "not 9 digits"
    if s.startswith("00"):
        return False, "coastal station MMSI (00MIDxxxx)"
    if s.startswith("111"):
        return False, "SAR aircraft MMSI (111MIDxxx)"
    if s.startswith("99"):
        return False, "aid-to-navigation MMSI (99MIDxxxx)"
    if s.startswith("98"):
        return False, "craft-associated MMSI (98MIDxxxx)"
    mid = int(s[:3])
    if not (_VALID_MID_LO <= mid <= _VALID_MID_HI):
        return False, f"MID {mid} outside ITU ship range {_VALID_MID_LO}-{_VALID_MID_HI}"
    return True, "ok"


def imo_check_digit_ok(imo: int) -> bool:
    s = str(imo)
    if len(s) != 7 or not s.isdigit():
        return False
    return sum(int(s[i]) * (7 - i) for i in range(6)) % 10 == int(s[6])


def duplicate_mmsi(pos_a, pos_b, dt_s: float, max_speed_kn: float) -> tuple[bool, float]:
    if dt_s <= 0:
        dt_s = 1.0
    sep = haversine_m(pos_a, pos_b)
    achievable = max_speed_kn * 1.3 * 1852.0 / 3600.0 * dt_s
    return sep > max(achievable, 500.0), sep


def validate_identity(mmsi: int, imo: int | None = None, *, churn_count: int = 0,
                      duplicate: bool = False, duplicate_separation_m: float | None = None) -> IdentityResult:
    reasons: list[str] = []
    m_ok, m_reason = mmsi_structural(mmsi)
    if not m_ok:
        reasons.append(f"MMSI: {m_reason}")
    i_ok: bool | None = None
    if imo is not None:
        i_ok = imo_check_digit_ok(imo)
        if not i_ok:
            reasons.append(f"IMO {imo} fails check digit")
    if duplicate:
        reasons.append("duplicate MMSI: simultaneous incompatible positions")
    if churn_count >= 2:
        reasons.append(f"{churn_count} identity-field changes in retention window")
    clean = m_ok and (i_ok in (True, None)) and not duplicate and churn_count < 2
    return IdentityResult(clean=clean, mmsi_valid=m_ok, imo_valid=i_ok, churn_count=churn_count,
                          duplicate=duplicate, reasons=tuple(reasons),
                          computed_from={"mmsi": mmsi, "mmsi_reason": m_reason, "imo": imo,
                                         "imo_valid": i_ok, "churn_count": churn_count,
                                         "duplicate": duplicate,
                                         "duplicate_separation_m": duplicate_separation_m})
