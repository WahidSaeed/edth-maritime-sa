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


# --------------------------------------------------------------------------
# the demo month
# --------------------------------------------------------------------------
#
# The seeded harness above scores one instant. This one scores thirty days,
# which buys two numbers the single window cannot produce:
#
#   * a false-alarm rate with a real denominator. Sixteen of the thirty days
#     have nothing planted on them, and "the queue was empty on all sixteen"
#     is a claim about restraint that no amount of hit-rate can substitute
#     for. Section 12 asks for alerts per operator-hour; a month of quiet
#     days is what makes that figure mean anything.
#   * gap classification as a scored outcome rather than a rendered label.
#     Four of the cases are silences, and the thing being tested is which of
#     the four causes the classifier attributed them to -- getting "quiet
#     queue" for the wrong reason is a failure that a queue-only assertion
#     cannot see.


@dataclass(slots=True)
class MonthDayResult:
    index: int
    date: str
    vignette: str | None
    passed: bool
    n_queue: int
    n_monitoring: int
    rank: int | None
    p_threat: float
    action: str | None
    gap_class: str | None
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "date": self.date,
            "vignette": self.vignette,
            "passed": self.passed,
            "n_queue": self.n_queue,
            "n_monitoring": self.n_monitoring,
            "rank": self.rank,
            "p_threat": round(self.p_threat, 3),
            "action": self.action,
            "gap_class": self.gap_class,
            "reasons": self.reasons,
        }


@dataclass(slots=True)
class MonthReport:
    days: list[MonthDayResult]
    n_cases: int
    n_pass: int
    n_quiet: int
    n_quiet_clean: int
    alerts_per_operator_hour: float
    precision_at_5: float
    median_lead_s: float | None
    brier: float

    @property
    def ok(self) -> bool:
        return self.n_pass == self.n_cases and self.n_quiet_clean == self.n_quiet

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": {
                "cases": self.n_cases,
                "passed": self.n_pass,
                "quiet_days": self.n_quiet,
                "quiet_days_clean": self.n_quiet_clean,
                "alerts_per_operator_hour": round(self.alerts_per_operator_hour, 4),
                "precision_at_5": round(self.precision_at_5, 3),
                "median_lead_s": None if self.median_lead_s is None else round(self.median_lead_s, 1),
                "brier": round(self.brier, 4),
            },
            "days": [d.to_dict() for d in self.days],
        }

    def render(self) -> str:
        d = self.to_dict()["summary"]
        lines = [
            "RETRO-VALIDATION -- 30-day synthetic month",
            "-" * 72,
            f"scenario days: {d['cases']}   passed: {d['passed']}",
            f"quiet days:    {d['quiet_days']}   stayed quiet: {d['quiet_days_clean']}",
            f"alerts / operator-hour:            {d['alerts_per_operator_hour']}",
            f"precision@5 (scenario days):       {d['precision_at_5']}",
            f"median lead time (s):              {d['median_lead_s']}",
            f"calibration (Brier, lower better): {d['brier']}",
            "-" * 72,
        ]
        for r in self.days:
            if r.vignette is None:
                if r.passed:
                    continue        # a quiet day that stayed quiet needs no line
                lines.append(f"[FAIL] {r.date} (quiet)           raised {r.n_queue} alert(s)")
                continue
            mark = "PASS" if r.passed else "FAIL"
            lines.append(
                f"[{mark}] {r.date} {r.vignette:<20} rank={r.rank} p={r.p_threat:.2f} "
                f"action={r.action or '-'}"
                + (f" gap={r.gap_class}" if r.gap_class else "")
            )
            for reason in r.reasons:
                lines.append(f"        - {reason}")
        return "\n".join(lines)


def _gap_class_of(scene: Any, contact_id: str) -> str | None:
    """The classification of the longest silence on one hull's track."""

    contact = scene.contact(contact_id)
    gaps = list(getattr(contact.track, "gaps", ()) or ()) if contact else []
    if not gaps:
        return None
    worst = max(gaps, key=lambda g: g.end_t - g.start_t)
    return worst.classification.value


def run_month_retro(*, seed: int = 7) -> MonthReport:
    """Build and score every day of the demo month."""

    from .month import VIGNETTE_BY_ID, build_month_scene, month_days

    results: list[MonthDayResult] = []
    calib: list[tuple[float, int]] = []
    leads: list[float] = []
    total_alerts = 0
    hits = misses = 0

    for day in month_days(seed=seed):
        bundle = build_month_scene(day.start + 3600.0, seed=seed)
        watch = run_watch(bundle.scene, bundle.feed)
        pr = watch.prioritisation
        total_alerts += len(pr.queue)

        if day.vignette is None:
            # Nothing was planted. Anything in the queue is a false alarm.
            results.append(MonthDayResult(
                index=day.index, date=day.date, vignette=None,
                passed=not pr.queue, n_queue=len(pr.queue), n_monitoring=len(pr.monitoring),
                rank=None, p_threat=0.0, action=None, gap_class=None,
                reasons=[] if not pr.queue
                else [f"{q.contact_id} -> {q.recommended_action.value}" for q in pr.queue[:3]],
            ))
            continue

        v = VIGNETTE_BY_ID[day.vignette]
        q = next((x for x in pr.queue if x.contact_id == v.contact_id), None)
        node = q or next(
            (x for x in pr.suppressed + pr.monitoring if x.contact_id == v.contact_id), None
        )
        reasons: list[str] = []
        ok = True

        if bundle.scene.contact(v.contact_id) is None:
            ok = False
            reasons.append(f"{v.contact_id} is not in the scene at all")

        if v.expect_rank is None:
            if pr.queue:
                ok = False
                reasons.append(
                    "expected an empty queue; got "
                    + ", ".join(f"{x.contact_id}->{x.recommended_action.value}" for x in pr.queue[:3])
                )
            else:
                reasons.append(f"queue empty; {len(pr.monitoring)} contact(s) monitored, not alerted")
        else:
            if q is None:
                ok = False
                reasons.append(f"expected {v.contact_id} in the queue, it is absent")
            elif q.rank > v.expect_rank:
                ok = False
                reasons.append(f"expected rank <= {v.expect_rank}, got {q.rank}")
            if q is not None and q.recommended_action.value != v.expect:
                ok = False
                reasons.append(f"expected action {v.expect}, got {q.recommended_action.value}")

        gap_class = _gap_class_of(bundle.scene, v.contact_id)
        if v.expect_gap is not None:
            if gap_class != v.expect_gap:
                ok = False
                reasons.append(f"expected the silence classified {v.expect_gap}, got {gap_class}")
            else:
                reasons.append(f"silence classified {gap_class}")

        p_threat = node.p_threat if node else 0.0
        calib.append((p_threat, 1 if v.threat else 0))
        if q is not None and q.time_critical:
            lead = q.slack_s if q.slack_s is not None else q.seconds_to_deadline
            if lead is not None:
                leads.append(lead)

        # Precision@5 for this day: of the five entries an operator would
        # actually work, how many belong to the event that was planted.
        # Everything else in the top five is scenery the system should have
        # left alone, and counts against it.
        group = set(v.hulls)
        for x in pr.top(5):
            if x.contact_id in group:
                hits += 1
            else:
                misses += 1

        results.append(MonthDayResult(
            index=day.index, date=day.date, vignette=day.vignette, passed=ok,
            n_queue=len(pr.queue), n_monitoring=len(pr.monitoring),
            rank=q.rank if q else None, p_threat=p_threat,
            action=node.recommended_action.value if node else None,
            gap_class=gap_class, reasons=reasons,
        ))

    cases = [r for r in results if r.vignette is not None]
    quiet = [r for r in results if r.vignette is None]
    return MonthReport(
        days=results,
        n_cases=len(cases),
        n_pass=sum(1 for r in cases if r.passed),
        n_quiet=len(quiet),
        n_quiet_clean=sum(1 for r in quiet if r.passed),
        alerts_per_operator_hour=total_alerts / (len(results) * 24.0),
        precision_at_5=hits / (hits + misses) if (hits + misses) else 0.0,
        median_lead_s=statistics.median(leads) if leads else None,
        brier=sum((p - y) ** 2 for p, y in calib) / len(calib) if calib else 0.0,
    )
