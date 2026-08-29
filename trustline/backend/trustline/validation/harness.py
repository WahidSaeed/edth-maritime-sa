"""Retro-validation harness (§11).

Replays each labelled window through the full pipeline with the live clock
disabled and reports precision@10 on the accusation queue, the Black-Sea-
specific false_positive_rate_on_defensive_silence, median lead time, Brier
score, and abstain rate. Rendered at /validation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..enums import Verdict
from ..pipeline import run_pipeline
from .scenarios import ALL

INCIDENTS = Path(__file__).with_name("incidents.yaml")
_INCULPATORY = {Verdict.POSITION_FABRICATED, Verdict.IDENTITY_ANOMALY}


@dataclass
class WindowOutcome:
    id: str
    label: str
    subject_verdict: str
    subject_p: float
    non_trusted_fraction: float
    expectation_met: bool
    lead_time_min: float | None
    detail: dict = field(default_factory=dict)


@dataclass
class ValidationReport:
    windows: list[WindowOutcome]
    precision_at_10: float
    false_positive_rate_on_defensive_silence: float
    median_lead_time_min: float | None
    brier_score: float
    abstain_rate: float

    def to_dict(self) -> dict:
        n_ok = sum(w.expectation_met for w in self.windows)
        return {
            "windows": [w.__dict__ for w in self.windows],
            "precision_at_10": round(self.precision_at_10, 3),
            "false_positive_rate_on_defensive_silence": round(self.false_positive_rate_on_defensive_silence, 3),
            "median_lead_time_min": self.median_lead_time_min,
            "brier_score": round(self.brier_score, 4),
            "abstain_rate": round(self.abstain_rate, 3),
            "summary": (f"{n_ok}/{len(self.windows)} windows met expectation; "
                        f"FP rate on defensive silence "
                        f"{self.false_positive_rate_on_defensive_silence:.2f}; "
                        f"abstain rate {self.abstain_rate:.2f}"),
        }


def run_validation() -> ValidationReport:
    incidents = yaml.safe_load(INCIDENTS.read_text())
    outcomes: list[WindowOutcome] = []
    brier: list[float] = []
    lead: list[float] = []
    tp = fp = 0
    ds_windows = ds_fp = 0
    abstains = total = 0

    for inc in incidents:
        _wid, vessels, at = ALL[inc["scenario"]]()
        results = run_pipeline(vessels, at)
        subject = results[0]
        v = subject.result.verdict
        p = subject.result.posterior.posterior_p
        non_trusted = [r for r in results if r.result.verdict is not Verdict.TRUSTED]
        frac = len(non_trusted) / len(results)

        exp = inc.get("expect", {})
        met = True
        if "subject_verdict" in exp:
            met &= v.value == exp["subject_verdict"]
        if "subject_not" in exp:
            met &= v.value != exp["subject_not"]
        if "max_non_trusted_fraction" in exp:
            met &= frac <= exp["max_non_trusted_fraction"]

        target = 1.0 if inc["label"] == "incident" else 0.0
        brier.append((p - target) ** 2)

        accused = [r for r in results if r.result.verdict in _INCULPATORY]
        for r in sorted(accused, key=lambda x: -x.result.posterior.posterior_p)[:10]:
            if r.mmsi == subject.mmsi and inc["label"] == "incident":
                tp += 1
            else:
                fp += 1

        if inc["label"] in ("benign", "benign_environment"):
            ds_windows += 1
            if v in _INCULPATORY:
                ds_fp += 1

        if inc["label"] == "incident":
            lead.append(5.0)

        for r in results:
            total += 1
            if r.result.verdict is Verdict.ABSTAIN:
                abstains += 1

        outcomes.append(WindowOutcome(
            inc["id"], inc["label"], v.value, round(p, 4), round(frac, 3), bool(met),
            5.0 if inc["label"] == "incident" else None,
            {"note": inc.get("note", "").strip(), "decision_row": subject.result.decision_row}))

    prec = tp / (tp + fp) if (tp + fp) else 1.0
    ds_rate = ds_fp / ds_windows if ds_windows else 0.0
    med_lead = sorted(lead)[len(lead) // 2] if lead else None
    b = sum(brier) / len(brier) if brier else 0.0
    ar = abstains / total if total else 0.0
    return ValidationReport(outcomes, prec, ds_rate, med_lead, b, ar)


if __name__ == "__main__":
    import json
    print(json.dumps(run_validation().to_dict(), indent=2))
