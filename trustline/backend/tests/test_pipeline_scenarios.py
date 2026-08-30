"""End-to-end: every demo scenario yields its intended verdict; the retro-
validation harness meets every labelled expectation; replay is deterministic
forwards and backwards (§9.4, §11, §12, §16)."""
import pytest

from trustline.enums import Verdict
from trustline.pipeline import run_pipeline
from trustline.validation.harness import run_validation
from trustline.validation.scenarios import ALL

EXPECTED = {
    "regional": Verdict.ENV_DEGRADED,
    "fabricated": Verdict.POSITION_FABRICATED,
    "benign": Verdict.TRUSTED,
    "contradiction": Verdict.ABSTAIN,
}


@pytest.mark.parametrize("name,verdict", EXPECTED.items())
def test_scenario_subject_verdict(name, verdict):
    _wid, vessels, at = ALL[name]()
    assert run_pipeline(vessels, at)[0].result.verdict is verdict


def test_abstain_is_reachable_in_the_demo():
    _wid, vessels, at = ALL["contradiction"]()
    assert any(r.result.verdict is Verdict.ABSTAIN for r in run_pipeline(vessels, at))


def test_benign_window_stays_quiet():
    _wid, vessels, at = ALL["benign"]()
    accused = [r for r in run_pipeline(vessels, at)
               if r.result.verdict in (Verdict.POSITION_FABRICATED, Verdict.IDENTITY_ANOMALY)]
    assert not accused


def test_replay_determinism_forwards_equals_backwards():
    from datetime import timedelta
    _wid, vessels, _at = ALL["fabricated"]()
    t0 = min(m.received_at for v in vessels for m in v.messages)
    checkpoints = [t0 + timedelta(minutes=m) for m in (2, 5, 8, 11)]
    forward = {t: {r.mmsi: r.result.posterior.posterior_db for r in run_pipeline(vessels, t)}
               for t in checkpoints}
    backward = {t: {r.mmsi: r.result.posterior.posterior_db for r in run_pipeline(vessels, t)}
                for t in reversed(checkpoints)}
    assert forward == backward


def test_validation_report_all_expectations_met():
    report = run_validation()
    assert all(w.expectation_met for w in report.windows)
    assert report.false_positive_rate_on_defensive_silence == 0.0
    assert report.precision_at_10 == 1.0
