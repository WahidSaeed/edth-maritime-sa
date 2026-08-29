"""The evidence ledger: log-likelihood ratios accumulated in decibans.

Build plan Section 4F. Instead of a weighted sum of flags, every indicator
contributes an additive term to a log-odds total, reported in decibans
(1 deciban = 10*log10 of an odds ratio). Properties this buys us, all of
which the challenge scores:

* Each term is separable and individually challengeable.
* Every term points back to a raw record via ``provenance``.
* Exculpatory evidence has a natural home: it is just a negative term.
* The causal jam/spoof table (tech doc) drops in cleanly, because an
  exculpatory term can be marked as only applying when GNSS interference is
  actually present, and only to jamming-caused indicator classes.

The ledger is deliberately not a classifier. It produces a posterior
probability *and* the decomposition that justifies it.

Two things the bare sum of terms does not give you, both of which live here:

* **Family caps.** Adding LLRs assumes conditional independence, which several
  of our terms plainly violate. Every term carries a ``key`` into
  :mod:`maritime_sa.weights`; correlated keys share a family whose summed
  contribution is clamped before it reaches the posterior. The clamp is
  rendered, never silent -- see :meth:`EvidenceLedger.render_table`.
* **Considered and rejected.** A ledger that only lists what fired is a
  prosecution case. :meth:`EvidenceLedger.reject` records the hypotheses that
  were tested and did not survive, with the number that killed each one, and
  serialising an accusation without any of them raises.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .weights import FamilyContribution, weights


class TermKind(str, Enum):
    PRIOR = "prior"
    INCRIMINATING = "incriminating"
    EXCULPATORY = "exculpatory"
    OBSERVATION = "observation"  # recorded for the report, carries 0 dB


def prob_to_db(p: float) -> float:
    """Probability -> log-odds in decibans."""

    p = min(max(p, 1e-9), 1.0 - 1e-9)
    return 10.0 * math.log10(p / (1.0 - p))


def db_to_prob(db: float) -> float:
    """Log-odds in decibans -> probability."""

    odds = 10.0 ** (db / 10.0)
    return odds / (1.0 + odds)


def _base_rate() -> float:
    """Prior P(threat) for a contact we know nothing else about."""

    return weights().prior.get("BASE_RATE_THREAT", 0.05)


@dataclass(frozen=True, slots=True)
class LedgerTerm:
    """One separable piece of evidence.

    Parameters
    ----------
    name:
        Short human-readable label, e.g. ``"declared 24 m vs observed ~180 m"``.
    delta_db:
        Signed contribution to the log-odds total. Positive incriminates,
        negative exculpates.
    kind:
        See :class:`TermKind`.
    provenance:
        Free-form dict that must let a reviewer find the raw record: message
        ids, frame hashes, dataset names, timestamps.
    jam_immune:
        ``True`` for indicators that GNSS jamming physically cannot produce
        (duplicate MMSI, bad IMO check digit, hull-size mismatch, reported
        velocity contradicted by observed bearing rate). These keep full
        weight even inside a denial zone. See tech doc causal table.
    requires_interference:
        For exculpatory terms only: this discount is applied *only* when the
        ambient interference field says denial is plausibly present. Stops an
        adversary hiding inside a jammed region for free.
    """

    name: str
    delta_db: float
    kind: TermKind
    provenance: dict[str, Any] = field(default_factory=dict)
    jam_immune: bool = False
    requires_interference: bool = False
    key: str | None = None

    @property
    def family(self) -> str | None:
        """The correlated-term family this key belongs to, if any."""

        fam = weights().family_for(self.key)
        return None if fam is None else fam.name

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "key": self.key,
            "family": self.family,
            "delta_db": round(self.delta_db, 2),
            "kind": self.kind.value,
            "jam_immune": self.jam_immune,
            "requires_interference": self.requires_interference,
            "provenance": self.provenance,
        }


class EmptyEvidenceError(ValueError):
    """An accusation was serialised with nothing considered and rejected.

    Deliberately an exception rather than an empty list in the payload: a card
    that accuses a hull and shows no alternative hypothesis is the failure mode
    the ledger exists to prevent, and it should fail loudly at the point it is
    written, not be noticed by a reader later.
    """


@dataclass(frozen=True, slots=True)
class RejectedHypothesis:
    """An innocent explanation that was tested and did not hold.

    ``rejected_because`` must carry the *number* that killed it -- "only 2 of
    31 nearby tracks were degraded", not "the neighbourhood test failed". The
    figure is what a challenge to the verdict argues with.
    """

    hypothesis: str
    rejected_because: str
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "hypothesis": self.hypothesis,
            "rejected_because": self.rejected_because,
            "provenance": self.provenance,
        }


@dataclass(slots=True)
class EvidenceLedger:
    """Accumulates :class:`LedgerTerm` s for one hypothesis about one contact.

    The hypothesis is always phrased the same way: *this contact is a threat
    that warrants a protective action now*. ``P(threat)`` from
    :meth:`probability` feeds the prioritisation engine; the rendered table
    feeds the evidence card and the forensic package.
    """

    contact_id: str
    hypothesis: str = "threat warranting protective action"
    prior_db: float = field(default_factory=lambda: prob_to_db(_base_rate()))
    terms: list[LedgerTerm] = field(default_factory=list)
    rejected: list[RejectedHypothesis] = field(default_factory=list)

    def add(self, term: LedgerTerm) -> "EvidenceLedger":
        self.terms.append(term)
        return self

    def extend(self, terms: list[LedgerTerm]) -> "EvidenceLedger":
        self.terms.extend(terms)
        return self

    def incriminating(self, name: str, delta_db: float, /, *, key: str | None = None, **prov: Any) -> "EvidenceLedger":
        if delta_db < 0:
            raise ValueError("incriminating term must be >= 0 dB")
        return self.add(LedgerTerm(name, delta_db, TermKind.INCRIMINATING, prov, key=key))

    def exculpatory(self, name: str, delta_db: float, /, *, key: str | None = None, **prov: Any) -> "EvidenceLedger":
        if delta_db > 0:
            raise ValueError("exculpatory term must be <= 0 dB")
        return self.add(LedgerTerm(name, delta_db, TermKind.EXCULPATORY, prov, key=key))

    def observation(self, name: str, /, *, key: str | None = None, **prov: Any) -> "EvidenceLedger":
        return self.add(LedgerTerm(name, 0.0, TermKind.OBSERVATION, prov, key=key))

    def reject(self, hypothesis: str, because: str, /, **prov: Any) -> "EvidenceLedger":
        """Record an innocent explanation that was tested and did not hold."""

        self.rejected.append(RejectedHypothesis(hypothesis, because, prov))
        return self

    def extend_rejected(self, rejected: list[RejectedHypothesis]) -> "EvidenceLedger":
        self.rejected.extend(rejected)
        return self

    # -- scoring -----------------------------------------------------------

    def _suppressed(self, t: LedgerTerm, interference_present: bool) -> bool:
        """Is this discount switched off because no denial is present?"""

        return (
            t.kind is TermKind.EXCULPATORY
            and t.requires_interference
            and not interference_present
        )

    def score(self, *, interference_present: bool = False) -> tuple[float, list[FamilyContribution]]:
        """Posterior in decibans, plus what each correlated family contributed.

        Terms outside a family are summed straight. Terms inside one are summed
        within the family and the total clamped to the family's cap *before* it
        joins the posterior, because the members are readings of one underlying
        fact rather than independent draws.
        """

        active = [t for t in self.terms if not self._suppressed(t, interference_present)]
        total, families = weights().apply((t.key, t.delta_db) for t in active)
        return self.prior_db + total, families

    def posterior_db(self, *, interference_present: bool = False) -> float:
        return self.score(interference_present=interference_present)[0]

    def probability(self, *, interference_present: bool = False) -> float:
        return db_to_prob(self.posterior_db(interference_present=interference_present))

    def family_contributions(self, *, interference_present: bool = False) -> list[FamilyContribution]:
        return self.score(interference_present=interference_present)[1]

    def has_jam_immune_incrimination(self) -> bool:
        """Any positive evidence that survives a denial zone?

        Used by the spoof-vs-jam logic: if a hull fails a jam-immune test we
        do not let the ambient field talk us out of it.
        """

        return any(
            t.jam_immune and t.delta_db > 0 and t.kind is TermKind.INCRIMINATING
            for t in self.terms
        )

    def accuses(self) -> bool:
        """Does this ledger carry positive evidence against the contact?

        The trigger for requiring considered-and-rejected: a ledger that says
        nothing against a hull owes no alternative explanation, but one that
        does owes the alternatives it ruled out.
        """

        return any(t.delta_db > 0 for t in self.terms)

    # -- reporting -------------------------------------------------------

    def render_table(self, *, interference_present: bool = False) -> str:
        """The Section 4F table, as plain text for the evidence card."""

        width = 58
        lines = [f"hypothesis: {self.hypothesis}  [contact {self.contact_id}]", "-" * width]
        lines.append(f"{'prior (base rate)':<{width - 8}}{self.prior_db:>+7.1f} dB")
        for t in self.terms:
            suppressed = self._suppressed(t, interference_present)
            label = t.name if not suppressed else f"{t.name} [n/a: no interference]"
            tag = " (jam-immune)" if t.jam_immune else ""
            shown = 0.0 if suppressed else t.delta_db
            lines.append(f"{label + tag:<{width - 8}}{shown:>+7.1f} dB")

        db, families = self.score(interference_present=interference_present)

        # Show every clamp. A discount silently shrunk between the table and
        # the total is exactly the kind of thing that destroys a witness.
        clamped = [f for f in families if f.clamped]
        if clamped:
            lines.append("-" * width)
            lines.append("CORRELATED-TERM CAPS (applied before the posterior)")
            for f in clamped:
                lines.append(
                    f"  {f.family}: {f.raw_db:+.1f} -> {f.applied_db:+.1f} dB "
                    f"(cap {f.cap:+.0f}) over {', '.join(f.keys)}"
                )
                lines.append(f"      {f.why}")

        if self.rejected:
            lines.append("-" * width)
            lines.append("CONSIDERED AND REJECTED")
            for r in self.rejected:
                lines.append(f"  - {r.hypothesis}")
                lines.append(f"      rejected: {r.rejected_because}")

        lines.append("-" * width)
        lines.append(f"{'posterior':<{width - 8}}{db:>+7.1f} dB  ~ {db_to_prob(db):.2f}")
        lines.append(f"weights {weights().version} {weights().sha256[:19]}...")
        return "\n".join(lines)

    def to_dict(self, *, interference_present: bool = False, strict: bool = True) -> dict[str, Any]:
        """Serialise the ledger.

        Raises :class:`EmptyEvidenceError` when the ledger accuses a contact
        and nothing was considered and rejected. Pass ``strict=False`` only to
        inspect a half-built ledger; never for anything an operator reads.
        """

        if strict and self.accuses() and not self.rejected:
            raise EmptyEvidenceError(
                f"ledger for {self.contact_id} carries positive evidence but lists no "
                "considered-and-rejected hypotheses; an accusation must show what it ruled out"
            )

        db, families = self.score(interference_present=interference_present)
        return {
            "contact_id": self.contact_id,
            "hypothesis": self.hypothesis,
            "prior_db": round(self.prior_db, 2),
            "terms": [t.to_dict() for t in self.terms],
            "interference_present": interference_present,
            "posterior_db": round(db, 2),
            "probability": round(db_to_prob(db), 4),
            "contra_evidence": [
                t.to_dict() for t in self.terms if t.kind is TermKind.EXCULPATORY
            ],
            "considered_and_rejected": [r.to_dict() for r in self.rejected],
            "family_caps": [f.to_dict() for f in families],
            "weights_version": weights().version,
            "weights_hash": weights().sha256,
        }
