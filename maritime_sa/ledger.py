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
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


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

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "delta_db": round(self.delta_db, 2),
            "kind": self.kind.value,
            "jam_immune": self.jam_immune,
            "requires_interference": self.requires_interference,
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
    prior_db: float = prob_to_db(0.05)  # base rate: most contacts are benign
    terms: list[LedgerTerm] = field(default_factory=list)

    def add(self, term: LedgerTerm) -> "EvidenceLedger":
        self.terms.append(term)
        return self

    def extend(self, terms: list[LedgerTerm]) -> "EvidenceLedger":
        self.terms.extend(terms)
        return self

    def incriminating(self, name: str, delta_db: float, /, **prov: Any) -> "EvidenceLedger":
        if delta_db < 0:
            raise ValueError("incriminating term must be >= 0 dB")
        return self.add(LedgerTerm(name, delta_db, TermKind.INCRIMINATING, prov))

    def exculpatory(self, name: str, delta_db: float, /, **prov: Any) -> "EvidenceLedger":
        if delta_db > 0:
            raise ValueError("exculpatory term must be <= 0 dB")
        return self.add(LedgerTerm(name, delta_db, TermKind.EXCULPATORY, prov))

    def observation(self, name: str, /, **prov: Any) -> "EvidenceLedger":
        return self.add(LedgerTerm(name, 0.0, TermKind.OBSERVATION, prov))

    # -- scoring -----------------------------------------------------------

    def posterior_db(self, *, interference_present: bool = False) -> float:
        total = self.prior_db
        for t in self.terms:
            if t.kind is TermKind.EXCULPATORY and t.requires_interference and not interference_present:
                continue
            total += t.delta_db
        return total

    def probability(self, *, interference_present: bool = False) -> float:
        return db_to_prob(self.posterior_db(interference_present=interference_present))

    def has_jam_immune_incrimination(self) -> bool:
        """Any positive evidence that survives a denial zone?

        Used by the spoof-vs-jam logic: if a hull fails a jam-immune test we
        do not let the ambient field talk us out of it.
        """

        return any(
            t.jam_immune and t.delta_db > 0 and t.kind is TermKind.INCRIMINATING
            for t in self.terms
        )

    # -- reporting -------------------------------------------------------

    def render_table(self, *, interference_present: bool = False) -> str:
        """The Section 4F table, as plain text for the evidence card."""

        width = 58
        lines = [f"hypothesis: {self.hypothesis}  [contact {self.contact_id}]", "-" * width]
        lines.append(f"{'prior (base rate)':<{width - 8}}{self.prior_db:>+7.1f} dB")
        for t in self.terms:
            suppressed = (
                t.kind is TermKind.EXCULPATORY
                and t.requires_interference
                and not interference_present
            )
            label = t.name if not suppressed else f"{t.name} [n/a: no interference]"
            tag = " (jam-immune)" if t.jam_immune else ""
            shown = 0.0 if suppressed else t.delta_db
            lines.append(f"{label + tag:<{width - 8}}{shown:>+7.1f} dB")
        lines.append("-" * width)
        db = self.posterior_db(interference_present=interference_present)
        lines.append(f"{'posterior':<{width - 8}}{db:>+7.1f} dB  ~ {db_to_prob(db):.2f}")
        return "\n".join(lines)

    def to_dict(self, *, interference_present: bool = False) -> dict[str, Any]:
        return {
            "contact_id": self.contact_id,
            "hypothesis": self.hypothesis,
            "prior_db": round(self.prior_db, 2),
            "terms": [t.to_dict() for t in self.terms],
            "interference_present": interference_present,
            "posterior_db": round(self.posterior_db(interference_present=interference_present), 2),
            "probability": round(self.probability(interference_present=interference_present), 4),
            "contra_evidence": [
                t.to_dict() for t in self.terms if t.kind is TermKind.EXCULPATORY
            ],
        }
