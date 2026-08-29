"""Log-likelihood accumulation in decibans. dB = 10 * log10(LR).

Independence caveat (P2 / §8): LLR summation assumes conditional independence.
It does NOT hold for e.g. SUB_NOISE_JITTER + GRID_QUANTIZATION — both synthetic-
generator artefacts. Correlated keys are grouped into families in
evidence_weights.yaml and each family's summed contribution is clamped to its
cap BEFORE entering the posterior. Uncapped double-counting is how these systems
become overconfident.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..config import weights
from ..enums import EvidenceCategory
from .terms import EvidenceTerm


def db_to_p(db: float) -> float:
    return 1.0 / (1.0 + 10.0 ** (-db / 10.0))


def p_to_db(p: float) -> float:
    p = min(max(p, 1e-12), 1 - 1e-12)
    return 10.0 * math.log10(p / (1.0 - p))


@dataclass
class Ledger:
    prior_db: float
    terms: list[EvidenceTerm] = field(default_factory=list)
    _keys: set[str] = field(default_factory=set)

    def add(self, term: EvidenceTerm | None) -> "Ledger":
        if term is None or term.key in self._keys:
            return self
        self._keys.add(term.key)
        self.terms.append(term)
        return self

    def extend(self, terms) -> "Ledger":
        for t in terms:
            self.add(t)
        return self

    def _family_adjusted(self) -> tuple[float, list[dict]]:
        w = weights()
        by_family: dict[str, float] = {}
        loose = 0.0
        for t in self.terms:
            fam = w.family_of(t.key)
            if fam is None:
                loose += t.db
            else:
                by_family[fam] = by_family.get(fam, 0.0) + t.db
        caps: list[dict] = []
        fam_total = 0.0
        for fam, raw in by_family.items():
            cap = w.family_cap(fam)
            capped = _clamp_toward_zero(raw, cap)
            if abs(capped - raw) > 1e-9:
                caps.append({"family": fam, "raw_db": round(raw, 2), "capped_db": round(capped, 2)})
            fam_total += capped
        return loose + fam_total, caps

    def posterior(self) -> "Posterior":
        adj, caps = self._family_adjusted()
        db = self.prior_db + adj
        return Posterior(
            posterior_db=round(db, 3), posterior_p=round(db_to_p(db), 6),
            prior_db=self.prior_db, sum_terms_db=round(adj, 3), family_caps_applied=caps,
            weights_hash=weights().sha, weights_version=weights().version,
        )


def _clamp_toward_zero(value: float, cap: float) -> float:
    if cap >= 0:
        return min(value, cap) if value > 0 else value
    return max(value, cap) if value < 0 else value


@dataclass(frozen=True)
class Posterior:
    posterior_db: float
    posterior_p: float
    prior_db: float
    sum_terms_db: float
    family_caps_applied: list[dict]
    weights_hash: str
    weights_version: str

    def to_dict(self) -> dict:
        return {"posterior_db": self.posterior_db, "posterior_p": self.posterior_p,
                "prior_db": self.prior_db, "sum_terms_db": self.sum_terms_db,
                "family_caps_applied": self.family_caps_applied,
                "weights_hash": self.weights_hash, "weights_version": self.weights_version}


def term_from_weights(key: str, category: EvidenceCategory, *, source_refs=(), **computed) -> EvidenceTerm:
    return EvidenceTerm.make(key, weights().db(key), category, source_refs=tuple(source_refs), **computed)
