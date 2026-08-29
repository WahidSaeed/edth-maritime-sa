"""Golden-case tests on the §6.6 decision table, including both ABSTAIN rows."""
import pytest

from trustline.enums import CharacterClass, NeighborhoodClass, Observability, Verdict
from trustline.integrity.character import CharacterResult
from trustline.integrity.discriminator import CameraFinding, discriminate
from trustline.integrity.identity import validate_identity
from trustline.integrity.implausibility import PIS
from trustline.integrity.neighborhood import NeighborhoodResult
from trustline.models import InterferenceState

CLEAN = validate_identity(273123456, 9074729)


def pis(s):
    return PIS(s, s, 0.0, s, 0.0, 30, {})


def char(k, sigs=(), nat=()):
    return CharacterResult(1.0 if k is CharacterClass.SYNTHETIC else -1.0, k, tuple(sigs), tuple(nat),
                           0.5 if k is CharacterClass.SYNTHETIC else 14.0, {})


def nbhd(k, frac, peers=20):
    return NeighborhoodResult(k, frac, peers, 25, 0.0, False, True,
                              {"affected": int(frac * peers), "peers": peers, "isolated_frac": 0.1})


def test_trusted_when_pis_below_floor():
    r = discriminate(1, observability=Observability.FULL, pis=pis(0.1), identity=CLEAN)
    assert r.verdict is Verdict.TRUSTED and r.rejected


def test_identity_anomaly_when_pis_low_but_dirty():
    bad = validate_identity(993123456, 9074729)
    assert discriminate(1, observability=Observability.FULL, pis=pis(0.1), identity=bad).verdict is Verdict.IDENTITY_ANOMALY


def test_blind_abstains():
    r = discriminate(1, observability=Observability.BLIND, pis=pis(0.9), identity=CLEAN)
    assert r.verdict is Verdict.ABSTAIN and r.observability is Observability.BLIND


def test_regional_natural_high_env_degraded():
    r = discriminate(1, observability=Observability.FULL, pis=pis(0.6), identity=CLEAN,
                     character=char(CharacterClass.NATURAL, nat=("NATURAL_NOISE_SIGNATURE",)),
                     neighborhood=nbhd(NeighborhoodClass.REGIONAL, 0.45),
                     interference=InterferenceState(0.7, ("gpsjam",), 0.9))
    assert r.verdict is Verdict.ENV_DEGRADED and r.posterior.posterior_db < 0
    assert any(h.key == "ISOLATED_ANOMALY" for h in r.rejected)


def test_isolated_synthetic_low_position_fabricated():
    r = discriminate(1, observability=Observability.FULL, pis=pis(0.6), identity=CLEAN,
                     character=char(CharacterClass.SYNTHETIC, sigs=("SUB_NOISE_JITTER", "GRID_QUANTIZATION")),
                     neighborhood=nbhd(NeighborhoodClass.ISOLATED, 0.05),
                     interference=InterferenceState(0.1, ("gpsjam",), 0.9))
    assert r.verdict is Verdict.POSITION_FABRICATED and r.posterior.posterior_db > 0


def test_contradiction_regional_synthetic_high_abstains():
    r = discriminate(1, observability=Observability.FULL, pis=pis(0.6), identity=CLEAN,
                     character=char(CharacterClass.SYNTHETIC, sigs=("SUB_NOISE_JITTER",)),
                     neighborhood=nbhd(NeighborhoodClass.REGIONAL, 0.45),
                     interference=InterferenceState(0.8, ("gpsjam", "derived_ais"), 0.9))
    assert r.verdict is Verdict.ABSTAIN and "contradiction" in r.decision_row


def test_contradiction_isolated_natural_low_abstains():
    r = discriminate(1, observability=Observability.FULL, pis=pis(0.6), identity=CLEAN,
                     character=char(CharacterClass.NATURAL, nat=("NATURAL_NOISE_SIGNATURE",)),
                     neighborhood=nbhd(NeighborhoodClass.ISOLATED, 0.05),
                     interference=InterferenceState(0.1, ("gpsjam",), 0.9))
    assert r.verdict is Verdict.ABSTAIN


def test_insufficient_peers_abstains():
    r = discriminate(1, observability=Observability.FULL, pis=pis(0.6), identity=CLEAN,
                     character=char(CharacterClass.NEUTRAL),
                     neighborhood=nbhd(NeighborhoodClass.INSUFFICIENT_PEERS, 0.0, peers=2))
    assert r.verdict is Verdict.ABSTAIN


def test_camera_contradiction_forces_fabricated_even_at_low_pis():
    r = discriminate(1, observability=Observability.FULL, pis=pis(0.05), identity=CLEAN,
                     character=char(CharacterClass.NEUTRAL),
                     neighborhood=nbhd(NeighborhoodClass.AMBIGUOUS, 0.2),
                     interference=InterferenceState(0.3, ("gpsjam",), 0.9),
                     camera=CameraFinding(True, 6.3, "CAMERA_CONTRADICTION", ("visual_detection:1",)))
    assert r.verdict is Verdict.POSITION_FABRICATED
    assert any(t.key == "CAMERA_CONTRADICTION" for t in r.ledger.terms)


def test_determinism_same_inputs_same_posterior():
    kw = dict(observability=Observability.FULL, pis=pis(0.6), identity=CLEAN,
              character=char(CharacterClass.SYNTHETIC, sigs=("SUB_NOISE_JITTER",)),
              neighborhood=nbhd(NeighborhoodClass.ISOLATED, 0.05),
              interference=InterferenceState(0.1, ("gpsjam",), 0.9))
    assert discriminate(1, **kw).posterior.posterior_db == discriminate(1, **kw).posterior.posterior_db
