from trustline.integrity.identity import (
    duplicate_mmsi,
    imo_check_digit_ok,
    mmsi_structural,
    validate_identity,
)


def test_valid_mmsi():
    assert mmsi_structural(273123456)[0]


def test_aid_to_navigation_mmsi_rejected():
    ok, reason = mmsi_structural(993123456)
    assert not ok and "aid-to-navigation" in reason


def test_sar_aircraft_mmsi_rejected():
    assert not mmsi_structural(111213456)[0]


def test_imo_checksum():
    assert imo_check_digit_ok(9074729)
    assert not imo_check_digit_ok(9074728)


def test_duplicate_mmsi_detects_impossible_separation():
    dup, sep = duplicate_mmsi((30.0, 46.0), (32.0, 46.0), dt_s=120, max_speed_kn=20)
    assert dup and sep > 100_000


def test_clean_identity():
    assert validate_identity(273123456, 9074729).clean


def test_dirty_identity_not_clean():
    r = validate_identity(993123456, 9074728, churn_count=3)
    assert not r.clean and len(r.reasons) >= 2
