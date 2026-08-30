"""EvidenceCard assembly (§9.2) — the product's actual output.

`considered_and_rejected` and `limits` are REQUIRED, non-empty. Serialization
raises if either is empty. That constraint is the whole philosophy as a schema.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone

from ..enums import EvidenceCategory, Verdict

CODE_VERSION = "0.2.0"

_HEADLINES = {
    Verdict.TRUSTED: "Track integrity intact — what this vessel reports is internally consistent and corroborated.",
    Verdict.ENV_DEGRADED: "Position unreliable — regional GNSS interference, not vessel behaviour.",
    Verdict.IDENTITY_ANOMALY: "The identity this vessel broadcasts does not check out.",
    Verdict.POSITION_FABRICATED: "This vessel's reported motion is contradicted by independent observation.",
    Verdict.ABSTAIN: "Insufficient or contradictory evidence — escalated to the watch officer as a question.",
}


class EmptyEvidenceError(ValueError):
    pass


@dataclass
class EvidenceCard:
    mmsi: int
    computed_at: datetime
    result: object            # DiscriminatorResult
    inputs_digest: str

    def to_dict(self) -> dict:
        r = self.result
        post = r.posterior
        terms = r.ledger.terms
        obs = [_t(x) for x in terms if x.category is EvidenceCategory.OBSERVATION]
        inf = [_t(x) for x in terms if x.category is EvidenceCategory.INFERENCE]
        hyp = [_t(x) for x in terms if x.category is EvidenceCategory.HYPOTHESIS]
        rejected = [h.to_dict() for h in r.rejected]
        limits = list(r.limits)
        if not rejected:
            raise EmptyEvidenceError("considered_and_rejected must be non-empty (P3)")
        if not limits:
            raise EmptyEvidenceError("limits must be non-empty (P4)")
        return {
            "mmsi": self.mmsi,
            "computed_at": self.computed_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "verdict": str(r.verdict),
            "posterior_db": post.posterior_db, "posterior_p": post.posterior_p,
            "observability": str(r.observability),
            "headline": _HEADLINES.get(r.verdict, str(r.verdict)),
            "decision_row": r.decision_row,
            "observations": obs, "inferences": inf, "hypotheses": hyp,
            "considered_and_rejected": rejected, "limits": limits,
            "family_caps_applied": post.family_caps_applied,
            "weights_hash": post.weights_hash, "weights_version": post.weights_version,
            "code_version": CODE_VERSION, "inputs_digest": self.inputs_digest,
        }

    def to_json(self, **kw) -> str:
        return json.dumps(self.to_dict(), **kw)


def _t(t) -> dict:
    return {"key": t.key, "db": t.db, "summary": t.summary,
            "refs": list(t.source_refs), "computed_from": t.computed_from}


def inputs_digest(record_ids: list[str]) -> str:
    h = hashlib.sha256()
    for r in sorted(record_ids):
        h.update(str(r).encode())
    return "sha256:" + h.hexdigest()
