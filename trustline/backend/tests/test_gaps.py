from datetime import timedelta

from trustline.enums import GapClass
from trustline.tracks.gaps import GapContext, classify, open_gap
from tests.conftest import T0


def _gap(last=(31.0, 46.0), reappear=(31.0, 46.0), dur_s=1800):
    return open_gap(273123456, T0, T0 + timedelta(seconds=dur_s), last, reappear)


def _ctx(**kw):
    base = dict(static=None, last_nav_status=0, p_reception_at_last=0.9)
    base.update(kw)
    return GapContext(**base)


def test_coverage_poor_reception():
    g = classify(_gap(), _ctx(p_reception_at_last=0.2))
    assert g.classification is GapClass.COVERAGE
    assert "T1_coverage" in g.rationale


def test_stationary_moored():
    g = classify(_gap(reappear=(31.0001, 46.0001)), _ctx(last_nav_status=5))
    assert g.classification is GapClass.STATIONARY_MOORED


def test_defensive_silence_manifested_is_strong(cargo_static):
    g = classify(_gap(reappear=(31.02, 46.0)),
                 _ctx(static=cargo_static, starts_in_corridor_or_approach=True, manifested=True))
    assert g.classification is GapClass.DEFENSIVE_SILENCE
    assert g.rationale["T4_strength"] == "MANIFESTED"
    assert g.confidence >= 0.8


def test_defensive_silence_inferred_is_weak(cargo_static):
    g = classify(_gap(reappear=(31.02, 46.0)),
                 _ctx(static=cargo_static, starts_in_corridor_or_approach=True, manifested=False))
    assert g.classification is GapClass.DEFENSIVE_SILENCE
    assert g.rationale["T4_strength"] == "INFERRED"
    assert g.confidence < 0.7


def test_unexplained_is_last_resort(cargo_static):
    g = classify(_gap(reappear=(33.0, 46.0)),  # teleported
                 _ctx(static=cargo_static, starts_in_corridor_or_approach=True, manifested=True))
    assert g.classification is GapClass.UNEXPLAINED
    for k in ("T1_coverage", "T2_slot_collision", "T3_stationary_moored",
              "T4_defensive_silence", "T5_transmitter_fault"):
        assert k in g.rationale
