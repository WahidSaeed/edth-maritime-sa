"""Retro-validation harness (build plan Section 8).

"Even a handful of cases lets you say something no competing team can: 'On
this date, our queue would have put this vessel first, this many minutes
before the event, and here is the alert it would have raised.' Include at
least one case where the system correctly stays quiet."

Here the labelled set is drawn from the seeded scenario. In the real project
these are reconstructed 2023-2026 Black Sea incidents from open reporting
(Odesa prosecutor statements, IMO circulars, USPA releases, BlackSeaNews).
The metrics are the ones Section 12 says to report: precision@5,
alerts/operator-hour, median lead time, and calibration (Brier).
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any

from .detectors import ActionClass
from .pipeline import WatchResult, run_watch
from .scenario import build_watch_scene


@dataclass(frozen=True, slots=True)
class RetroCase:
    case_id: str
    contact_id: str
    label_is_threat: bool                 # ground truth for calibration
    expect_in_top_k: int | None           # rank <= this, or None if "stay quiet"
    expect_action_in: tuple[str, ...] = ()
    expect_min_lead_s: float | None = None
    note: str = ""


DEFAULT_CASES = (
    RetroCase("fast-contact", "EO-FAST-01", True, 1,
              (ActionClass.REQUEST_AIR_DEFENCE.value, ActionClass.WARN_MASTER.value),
              expect_min_lead_s=180.0,
              note="night low-freeboard contact closing on an anchored laden merchant"),
    RetroCase("identity-spoof", "AIS-271000999", True, 5,
              (ActionClass.GENERATE_DOSSIER.value,),
              note="stolen identity + synthetic-track fingerprints, neighbours clean"),
    RetroCase("ambient-jamming", "AIS-273345001", False, None, (),
              note="position anomaly shared by ~14 neighbours -- must be exculpated, stay quiet"),
    RetroCase("sts-shadow-fleet", "AIS-352001999", True, None,
              (ActionClass.GENERATE_DOSSIER.value,),
              note="STS outside anchorage + gap-then-reappear -- dossier, not dispatch"),
    RetroCase("drifting-mine", "EO-DRIFT-01", False, None,
              (ActionClass.HAZARD_BROADCAST.value,),
              note="drift matches current+wind -- hazard broadcast, not a threat alert"),
    RetroCase("clean-transit", "AIS-636020115", False, None, (),
              note="manifested merchant on route -- the system should stay silent"),
)


@dataclass(slots=True)
class CaseResult:
    case_id: str
    contact_id: str
    passed: bool
    rank: int | None
    in_queue: bool
    p_threat: float
    recommended_action: str | None
    lead_s: float | None
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "contact_id": self.contact_id,
            "passed": self.passed,
            "rank": self.rank,
            "in_queue": self.in_queue,
            "p_threat": round(self.p_threat, 3),
            "recommended_action": self.recommended_action,
            "lead_s": None if self.lead_s is None else round(self.lead_s, 1),
            "reasons": self.reasons,
        }


@dataclass(slots=True)
class RetroReport:
    cases: list[CaseResult]
    precision_at_5: float
    alerts_per_operator_hour: float
    median_lead_s: float | None
    brier: float
    n_pass: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": {
                "cases": len(self.cases),
                "passed": self.n_pass,
                "precision_at_5": round(self.precision_at_5, 3),
                "alerts_per_operator_hour": round(self.alerts_per_operator_hour, 2),
                "median_lead_s": None if self.median_lead_s is None else round(self.median_lead_s, 1),
                "brier": round(self.brier, 4),
            },
            "cases": [c.to_dict() for c in self.cases],
        }

    def render(self) -> str:
        d = self.to_dict()["summary"]
        lines = [
            "RETRO-VALIDATION",
            "-" * 64,
            f"cases: {d['cases']}   passed: {d['passed']}",
            f"precision@5:               {d['precision_at_5']}",
            f"alerts / operator-hour:    {d['alerts_per_operator_hour']}",
            f"median lead time (s):      {d['median_lead_s']}",
            f"calibration (Brier, lower better): {d['brier']}",
            "-" * 64,
        ]
        for c in self.cases:
            mark = "PASS" if c.passed else "FAIL"
            lines.append(
                f"[{mark}] {c.case_id:<18} rank={c.rank} p={c.p_threat:.2f} "
                f"action={c.recommended_action} lead={None if c.lead_s is None else int(c.lead_s)}s"
            )
            for r in c.reasons:
                lines.append(f"        - {r}")
        return "\n".join(lines)


def run_retro(cases: tuple[RetroCase, ...] = DEFAULT_CASES, *, window_hours: float = 6.0) -> RetroReport:
    bundle = build_watch_scene()
    result = run_watch(bundle.scene, bundle.feed)
    queue = {q.contact_id: q for q in result.prioritisation.queue}
    suppressed = {q.contact_id: q for q in result.prioritisation.suppressed}

    case_results: list[CaseResult] = []
    calib: list[tuple[float, int]] = []
    leads: list[float] = []

    for case in cases:
        q = queue.get(case.contact_id)
        s = suppressed.get(case.contact_id)
        node = q or s
        reasons: list[str] = []
        p_threat = node.p_threat if node else 0.0
        rank = q.rank if q else None
        action = node.recommended_action.value if node else None
        lead = node.slack_s if (node and node.slack_s is not None) else (
            node.seconds_to_deadline if node else None
        )

        ok = True
        if case.expect_in_top_k is not None:
            if q is None or q.rank > case.expect_in_top_k:
                ok = False
                reasons.append(f"expected rank <= {case.expect_in_top_k}, got {rank}")
            else:
                reasons.append(f"ranked {rank} (<= {case.expect_in_top_k})")
        else:
            # "stay quiet": not in the actionable top 5, or clearly low probability
            if q is not None and q.rank <= 5 and not q.abstain and q.recommended_action not in (
                ActionClass.HAZARD_BROADCAST,
                ActionClass.GENERATE_DOSSIER,
                ActionClass.NONE,
            ):
                ok = False
                reasons.append(f"expected the system to stay quiet, but it ranked {rank} with action {action}")
            else:
                reasons.append("system stayed quiet / non-dispatch as expected")

        if case.expect_action_in and node is not None:
            if action not in case.expect_action_in:
                ok = False
                reasons.append(f"expected action in {case.expect_action_in}, got {action}")

        if case.expect_min_lead_s is not None:
            if lead is None or lead < case.expect_min_lead_s:
                ok = False
                reasons.append(f"expected >= {case.expect_min_lead_s:.0f} s lead, got {lead}")
            else:
                leads.append(lead)
        elif lead is not None and case.label_is_threat and node and node.time_critical:
            leads.append(lead)

        calib.append((p_threat, 1 if case.label_is_threat else 0))
        case_results.append(
            CaseResult(
                case_id=case.case_id,
                contact_id=case.contact_id,
                passed=ok,
                rank=rank,
                in_queue=q is not None,
                p_threat=p_threat,
                recommended_action=action,
                lead_s=lead,
                reasons=reasons,
            )
        )

    top5 = result.prioritisation.top(5)
    threat_ids = {c.contact_id for c in cases if c.label_is_threat}
    if top5:
        hits = sum(1 for q in top5 if q.contact_id in threat_ids)
        precision_at_5 = hits / len(top5)
    else:
        precision_at_5 = 0.0

    alerts = len(result.prioritisation.queue)
    alerts_per_hour = alerts / max(window_hours, 1e-6)
    median_lead = statistics.median(leads) if leads else None
    brier = sum((p - y) ** 2 for p, y in calib) / len(calib) if calib else 0.0

    return RetroReport(
        cases=case_results,
        precision_at_5=precision_at_5,
        alerts_per_operator_hour=alerts_per_hour,
        median_lead_s=median_lead,
        brier=brier,
        n_pass=sum(1 for c in case_results if c.passed),
    )
