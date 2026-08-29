"""The scarce-asset decision (build plan Section 4E).

Not a weighted sum of flags. Rank on expected harm prevented per asset-hour:

    priority  ~  P(threat) x Consequence x P(action works | act now)
                 x InformationGain(acting)  /  cost of the asset

with these AOI-specific rules:

* time-to-irreversibility dominates -- the queue is a deadline-scheduling
  problem, not a scoreboard;
* consequence is people and hulls, not just cargo;
* feasibility gate -- never rank a contact no available asset can affect in
  time;
* the recommended action is the *cheapest sufficient* one;
* restraint term -- penalise repeat alerts on a cleared hull, and contacts
  already covered;
* an explicit abstain class must exist and fire visibly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .detectors import ACTION_COST, ACTION_LEAD_S, ActionClass, Indicator
from .ledger import EvidenceLedger, LedgerTerm, RejectedHypothesis, TermKind, db_to_prob
from .weights import db as W
from .scene import Scene

# Consequence multipliers, in "people and hulls" language (Section 4E).
CONSEQUENCE_WEIGHT = {
    "loaded merchant with crew alongside a berth": 1.0,
    "crew at risk near a mine danger area": 0.9,
    "crew at risk near a hazard zone": 0.85,
    "hazard to all corridor traffic": 0.7,
    "pre-attack survey of sensitive infrastructure": 0.45,
    "single manifested hull off route": 0.35,
    "single manifested hull off course": 0.35,
    "shadow-fleet cargo laundering (no time pressure)": 0.3,
    "sanctions evasion / stolen cargo (no time pressure)": 0.3,
    "unknown": 0.4,
}

# Abstain band: probability is genuinely uncertain and the sensors are weak.
ABSTAIN_P_LOW = 0.30
ABSTAIN_P_HIGH = 0.65


@dataclass(slots=True)
class QueueItem:
    contact_id: str
    rank: int
    priority: float
    p_threat: float
    posterior_db: float
    time_critical: bool
    deadline_t: float | None
    seconds_to_deadline: float | None
    slack_s: float | None                 # deadline - now - action lead time
    action_feasible: bool
    recommended_action: ActionClass
    consequence_class: str
    abstain: bool
    indicator_kinds: list[str]
    exposed: list[str]
    rationale: list[str]
    ledger: dict[str, Any]
    interference_present: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "contact_id": self.contact_id,
            "rank": self.rank,
            "priority": round(self.priority, 4),
            "p_threat": round(self.p_threat, 3),
            "posterior_db": round(self.posterior_db, 1),
            "time_critical": self.time_critical,
            "deadline_t": self.deadline_t,
            "seconds_to_deadline": None if self.seconds_to_deadline is None else round(self.seconds_to_deadline, 1),
            "slack_s": None if self.slack_s is None else round(self.slack_s, 1),
            "action_feasible": self.action_feasible,
            "recommended_action": self.recommended_action.value,
            "consequence_class": self.consequence_class,
            "abstain": self.abstain,
            "indicator_kinds": self.indicator_kinds,
            "exposed": self.exposed,
            "rationale": self.rationale,
            "interference_present": self.interference_present,
            "ledger": self.ledger,
        }


@dataclass(slots=True)
class PrioritisationResult:
    now: float
    queue: list[QueueItem]                                    # needs a scarce asset / analyst
    suppressed: list[QueueItem] = field(default_factory=list)  # feasibility-gated out / restrained
    monitoring: list[QueueItem] = field(default_factory=list)  # watch only, no action pending

    def top(self, n: int = 5) -> list[QueueItem]:
        return self.queue[:n]

    def to_dict(self) -> dict[str, Any]:
        return {
            "now": self.now,
            "queue": [q.to_dict() for q in self.queue],
            "suppressed": [q.to_dict() for q in self.suppressed],
            "monitoring": [q.to_dict() for q in self.monitoring],
        }


def _cheapest_sufficient(action: ActionClass, p_threat: float, time_critical: bool) -> ActionClass:
    """Downgrade an expensive action when the case is weak and not urgent."""

    if action in (ActionClass.GENERATE_DOSSIER, ActionClass.HAZARD_BROADCAST, ActionClass.ABSTAIN):
        return action
    if not time_critical and p_threat < 0.5 and action in (
        ActionClass.TASK_PATROL,
        ActionClass.TASK_ESCORT,
        ActionClass.REQUEST_AIR_DEFENCE,
    ):
        return ActionClass.WARN_MASTER
    return action


def _feasible_action(
    preferred: ActionClass, seconds_to_deadline: float | None
) -> tuple[ActionClass, bool, float | None]:
    """Cheapest action whose lead time fits before the deadline.

    Returns (action, feasible, slack_s). A contact that even the fastest
    protective action cannot reach in time is returned flagged infeasible and
    later pulled from the actionable queue (Section 4E: "Ranking things nobody
    can act on is how operators learn to ignore your tool.").
    """

    if seconds_to_deadline is None:
        return preferred, True, None
    ladder = [preferred] + [
        a
        for a in (ActionClass.REQUEST_AIR_DEFENCE, ActionClass.WARN_MASTER)
        if a != preferred
    ]
    for cand in ladder:
        slack = seconds_to_deadline - ACTION_LEAD_S.get(cand, 0)
        if slack >= 0:
            return cand, True, slack
    return preferred, False, seconds_to_deadline - ACTION_LEAD_S.get(preferred, 0)


def prioritise(
    scene: Scene,
    indicators: list[Indicator],
    *,
    extra_terms: dict[str, list[LedgerTerm]] | None = None,
    extra_rejected: dict[str, list[RejectedHypothesis]] | None = None,
) -> PrioritisationResult:
    """Fuse indicators per contact and produce the ranked dispatch queue."""

    extra_terms = extra_terms or {}
    extra_rejected = extra_rejected or {}
    by_contact: dict[str, list[Indicator]] = {}
    for ind in indicators:
        by_contact.setdefault(ind.contact_id, []).append(ind)

    items: list[QueueItem] = []
    suppressed: list[QueueItem] = []
    monitoring: list[QueueItem] = []

    for cid, inds in by_contact.items():
        contact = scene.contact(cid)
        interference_present = False
        if contact is not None and contact.last_pos is not None:
            interference_present = scene.interference.present_at(
                contact.last_pos.lat, contact.last_pos.lon, scene.now
            )

        ledger = EvidenceLedger(contact_id=cid)
        for ind in inds:
            ledger.extend(ind.terms)
        if contact is not None and contact.track is not None:
            for g in contact.track.gaps:
                ledger.add(g.ledger_term())
                # The gap classifier's rejected explanations, with the probe
                # values that rejected them.
                ledger.extend_rejected(g.rejected_hypotheses())
        ledger.extend(extra_terms.get(cid, []))
        # Whatever the spoof/jam discriminator considered and ruled out.
        ledger.extend_rejected(extra_rejected.get(cid, []))
        if contact is not None and contact.manifest is not None:
            mm = contact.manifest
            key = (
                "MANIFEST_TRANSIT_MASTER_CONTACTABLE"
                if mm.transit.master_contactable
                else "MANIFEST_TRANSIT_DECLARED"
            )
            ledger.exculpatory(
                f"declared transit {mm.transit.transit_id}"
                + (", master contactable" if mm.transit.master_contactable else ""),
                W(key),
                key=key,
                matched_on=mm.matched_on,
            )
        elif contact is not None:
            ledger.reject(
                "the contact is a declared, cooperative transit",
                "no row in the transit manifest matches this contact "
                "(uncorroborated, which is not the same as hostile)",
                contact_id=cid,
            )

        p_threat = ledger.probability(interference_present=interference_present)
        posterior_db = ledger.posterior_db(interference_present=interference_present)

        # hazards are not threats: route them out of the dispatch ranking
        hazard_only = all(ind.hazard_only for ind in inds)

        # deadline: soonest across indicators
        deadlines = [ind.deadline_t for ind in inds if ind.deadline_t is not None]
        deadline_t = min(deadlines) if deadlines else None
        time_critical = deadline_t is not None and (deadline_t - scene.now) < 3600.0

        # base action = most urgent indicator's recommendation
        primary = min(inds, key=lambda i: (i.deadline_t or math.inf))
        action = primary.recommended_action if not hazard_only else ActionClass.HAZARD_BROADCAST
        action = _cheapest_sufficient(action, p_threat, time_critical)

        seconds_to_deadline = None if deadline_t is None else deadline_t - scene.now
        action, feasible, slack_s = _feasible_action(action, seconds_to_deadline)

        # abstain: uncertain probability AND weak sensing
        vis = min((ind.visibility for ind in inds), default=1.0)
        abstain = (
            ABSTAIN_P_LOW <= p_threat <= ABSTAIN_P_HIGH
            and vis < 0.6
            and not ledger.has_jam_immune_incrimination()
        )
        if abstain:
            action = ActionClass.ABSTAIN

        # consequence
        cons_label = primary.consequence_class
        consequence = CONSEQUENCE_WEIGHT.get(cons_label, CONSEQUENCE_WEIGHT["unknown"])
        if contact is not None and contact.manifest is not None and contact.manifest.transit.laden and contact.manifest.transit.crew:
            consequence = max(consequence, 0.8)

        # P(action works | act now): comfortable slack -> ~1; negative -> ~0
        if slack_s is None:
            p_action = 0.85
        elif slack_s <= 0:
            p_action = 0.05
        else:
            p_action = 1.0 - math.exp(-slack_s / 600.0)

        info_gain = 1.0
        if action is ActionClass.GENERATE_DOSSIER:
            info_gain = 1.15  # a dossier is valuable even with no dispatch
        if abstain:
            info_gain = 0.6

        asset_cost = ACTION_COST.get(action, 1.0) or 0.1

        # restraint term (Section 4E)
        restraint = 1.0
        rationale: list[str] = []
        if cid in scene.cleared_contacts:
            restraint *= 0.15
            rationale.append("hull already cleared this watch -- alert suppressed weight")
        if cid in scene.covered_contacts:
            restraint *= 0.4
            rationale.append("contact already covered by an assigned asset")

        priority = (
            p_threat * consequence * p_action * info_gain * restraint / math.sqrt(asset_cost)
        )
        # time-critical, feasible contacts get lifted above the slow queue
        if time_critical and feasible and not abstain:
            priority *= 3.0
            rationale.append(f"time-critical: {int(deadline_t - scene.now)} s to irreversibility, action can take effect in time")
        elif time_critical and not feasible:
            rationale.append("time-critical but NO available action can take effect before the deadline")

        if interference_present:
            rationale.append("inside an active GNSS-denial region: jamming-caused indicators discounted, jam-immune ones kept")
        rationale.append(
            f"P(threat)={p_threat:.2f} x consequence={consequence:.2f} x P(act works)={p_action:.2f} "
            f"x infogain={info_gain:.2f} x restraint={restraint:.2f} / sqrt(cost={asset_cost:.1f})"
        )

        item = QueueItem(
            contact_id=cid,
            rank=0,
            priority=priority,
            p_threat=p_threat,
            posterior_db=posterior_db,
            time_critical=bool(time_critical),
            deadline_t=deadline_t,
            seconds_to_deadline=None if deadline_t is None else deadline_t - scene.now,
            slack_s=slack_s,
            action_feasible=feasible,
            recommended_action=action,
            consequence_class=cons_label,
            abstain=abstain,
            indicator_kinds=sorted({ind.kind for ind in inds}),
            exposed=sorted({e for ind in inds for e in ind.exposed}),
            rationale=rationale,
            ledger=ledger.to_dict(interference_present=interference_present),
            interference_present=interference_present,
        )

        no_action_pending = item.recommended_action is ActionClass.NONE
        if (not feasible and time_critical) or restraint < 0.2:
            suppressed.append(item)
        elif no_action_pending:
            monitoring.append(item)
        else:
            items.append(item)

    # Deadline scheduling: feasible time-critical items first, by slack
    # ascending; then everything else by priority descending.
    def sort_key(q: QueueItem) -> tuple:
        if q.time_critical and q.action_feasible and not q.abstain:
            return (0, q.slack_s if q.slack_s is not None else math.inf, -q.priority)
        return (1, 0.0, -q.priority)

    items.sort(key=sort_key)
    for i, q in enumerate(items, 1):
        q.rank = i
    suppressed.sort(key=lambda q: -q.priority)
    monitoring.sort(key=lambda q: -q.priority)

    return PrioritisationResult(
        now=scene.now, queue=items, suppressed=suppressed, monitoring=monitoring
    )
