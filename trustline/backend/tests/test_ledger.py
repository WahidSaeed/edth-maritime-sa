"""Property tests on the evidence ledger (§12)."""
import random

from hypothesis import given, settings
from hypothesis import strategies as st

from trustline.enums import EvidenceCategory
from trustline.evidence.ledger import Ledger, db_to_p, p_to_db
from trustline.evidence.terms import EvidenceTerm

KEYS = ["GAP_UNEXPLAINED", "SUB_NOISE_JITTER", "GRID_QUANTIZATION", "CONSTANT_DELTA",
        "NEIGHBORHOOD_REGIONAL", "NATURAL_NOISE_SIGNATURE", "IDENTITY_FULLY_VALID"]


def _term(key, db):
    return EvidenceTerm(key=key, db=db, category=EvidenceCategory.INFERENCE, summary=key,
                        source_refs=(), computed_from={})


@given(st.lists(st.tuples(st.sampled_from(KEYS), st.floats(-20, 20, allow_nan=False)),
                min_size=1, max_size=8, unique_by=lambda x: x[0]),
       st.floats(-15, 5, allow_nan=False))
@settings(max_examples=150)
def test_llr_sum_is_order_independent(terms, prior):
    a = Ledger(prior_db=prior)
    for k, db in terms:
        a.add(_term(k, db))
    shuffled = list(terms)
    random.Random(0).shuffle(shuffled)
    b = Ledger(prior_db=prior)
    for k, db in shuffled:
        b.add(_term(k, db))
    assert abs(a.posterior().posterior_db - b.posterior().posterior_db) < 1e-6


@given(st.floats(-100, 100, allow_nan=False))
def test_posterior_p_in_unit_interval(db):
    assert 0.0 <= db_to_p(db) <= 1.0


def test_family_cap_holds():
    led = Ledger(prior_db=0.0)
    for k in ("SUB_NOISE_JITTER", "GRID_QUANTIZATION", "CONSTANT_DELTA"):
        led.add(_term(k, 8))
    post = led.posterior()
    assert post.sum_terms_db <= 14.0 + 1e-9
    assert post.family_caps_applied and post.family_caps_applied[0]["family"] == "synthetic_artefact"


def test_exculpatory_family_cap_holds():
    led = Ledger(prior_db=0.0)
    led.add(_term("NEIGHBORHOOD_REGIONAL", -12))
    led.add(_term("NATURAL_NOISE_SIGNATURE", -7))
    led.add(_term("REGIONAL_INTERFERENCE_ACTIVE", -11))
    assert led.posterior().sum_terms_db >= -16.0 - 1e-9


def test_duplicate_key_added_once():
    led = Ledger(prior_db=0.0)
    led.add(_term("GAP_UNEXPLAINED", 7))
    led.add(_term("GAP_UNEXPLAINED", 7))
    assert len(led.terms) == 1


def test_db_p_roundtrip():
    for db in (-10, -3, 0, 6, 21):
        assert abs(p_to_db(db_to_p(db)) - db) < 1e-6
