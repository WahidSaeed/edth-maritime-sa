from trustline.enums import CharacterClass
from trustline.integrity.character import character
from tests.synth.injectors import (
    clean_track,
    inject_frozen_position,
    inject_grid_quantization,
    inject_natural_jamming,
    inject_sub_noise_jitter,
    inject_teleport_with_coherence,
)


def test_clean_track_is_neutral_or_natural():
    r = character(clean_track(40, sigma_m=5.0))
    assert r.klass in (CharacterClass.NEUTRAL, CharacterClass.NATURAL)
    assert "SUB_NOISE_JITTER" not in r.signatures


def test_sub_noise_jitter_detected_when_underway():
    r = character(inject_sub_noise_jitter(clean_track(40)))
    assert "SUB_NOISE_JITTER" in r.signatures and r.klass is CharacterClass.SYNTHETIC


def test_grid_quantization_detected():
    assert "GRID_QUANTIZATION" in character(inject_grid_quantization(clean_track(40), k=3)).signatures


def test_frozen_position_detected():
    assert "FROZEN_POSITION" in character(inject_frozen_position(clean_track(20))).signatures


def test_teleport_with_coherence_detected():
    r = character(inject_teleport_with_coherence(clean_track(40)), infeasible_jump_present=True)
    assert "TELEPORT_WITH_COHERENCE" in r.signatures


def test_natural_jamming_reads_natural():
    r = character(inject_natural_jamming(clean_track(40)))
    assert r.character_score < 0 and "NATURAL_NOISE_SIGNATURE" in r.natural_markers


def test_calibration_guard_stationary_vessel_not_synthetic():
    """A moored ship has near-zero jitter — that is not spoofing (§6.3 guard)."""
    from datetime import timedelta
    from trustline.models import Fix
    from tests.conftest import T0
    fixes = [Fix(t=T0 + timedelta(seconds=i * 10), lon=31.0, lat=46.0, sog_kn=0.0, cog_deg=0.0,
                 heading_deg=0.0, rot=0.0, nav_status=5, position_accuracy=True) for i in range(30)]
    r = character(fixes)
    assert "SUB_NOISE_JITTER" not in r.signatures
    assert r.klass is not CharacterClass.SYNTHETIC


def test_calibration_guard_decimated_feed_no_constant_delta():
    """1-min-cadence data must not trip CONSTANT_DELTA on a clean straight leg."""
    r = character(clean_track(30, step_s=60, sigma_m=4.0, sog_kn=14.0))
    assert "CONSTANT_DELTA" not in r.signatures
