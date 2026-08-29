import pytest

from maritime_sa.identity import (
    classify_mmsi,
    imo_check_digit_ok,
    mmsi_flag,
    mmsi_structure_ok,
)
from maritime_sa.ledger import EvidenceLedger, LedgerTerm, TermKind, db_to_prob, prob_to_db


def test_db_prob_roundtrip():
    for p in (0.01, 0.2, 0.5, 0.86, 0.99):
        assert db_to_prob(prob_to_db(p)) == pytest.approx(p, abs=1e-6)


def test_ledger_worked_example_from_build_plan():
    # Section 4F sample ledger -> +8 dB ~ 0.86
    led = EvidenceLedger(contact_id="X", prior_db=0.0)
    led.incriminating("flag/ownership/sanctions/prior dark", 5.0)
    led.incriminating("declared 24 m vs observed ~180 m", 14.0)
    led.incriminating("unexplained silence entering the approach", 8.0)
    led.exculpatory("region-wide GNSS interference active", -7.0)
    led.exculpatory("manifested transit, master contactable", -12.0)
    assert led.posterior_db() == pytest.approx(8.0)
    assert led.probability() == pytest.approx(0.86, abs=0.01)


def test_requires_interference_term_is_gated():
    led = EvidenceLedger(contact_id="X", prior_db=0.0)
    led.add(LedgerTerm("frozen position", 8.0, TermKind.INCRIMINATING))
    led.add(
        LedgerTerm(
            "ambient denial (only applies under interference)",
            -10.0,
            TermKind.EXCULPATORY,
            requires_interference=True,
        )
    )
    assert led.posterior_db(interference_present=False) == pytest.approx(8.0)
    assert led.posterior_db(interference_present=True) == pytest.approx(-2.0)


def test_jam_immune_incrimination_flag():
    led = EvidenceLedger(contact_id="X")
    led.add(LedgerTerm("duplicate MMSI", 18.0, TermKind.INCRIMINATING, jam_immune=True))
    assert led.has_jam_immune_incrimination()


def test_imo_check_digit():
    assert imo_check_digit_ok(9074729).ok          # a real, valid IMO
    assert not imo_check_digit_ok(9074720).ok
    assert not imo_check_digit_ok("12345").ok
    assert imo_check_digit_ok("IMO 9074729").ok


def test_mmsi_classification_and_structure():
    assert classify_mmsi(272123456) == "ship"
    assert classify_mmsi(992761234) == "aid_to_navigation"
    assert classify_mmsi("00227200") == "invalid"      # 8 digits
    assert mmsi_structure_ok(272123456).ok
    assert not mmsi_structure_ok(112123456).ok         # 1xx is not a ship station
    assert not mmsi_structure_ok(999999999).ok         # MID out of range
    assert mmsi_flag(272123456) == "Ukraine"
