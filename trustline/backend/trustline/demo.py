"""Demo runner (§16). Prints each scenario's subject EvidenceCard.
Deterministic, offline.  python -m trustline.demo
"""
from __future__ import annotations

import sys

from .evidence.card import EvidenceCard, inputs_digest
from .pipeline import run_pipeline
from .validation.scenarios import ALL


def main() -> int:
    for name, fn in ALL.items():
        wid, vessels, at = fn()
        res = {r.mmsi: r for r in run_pipeline(vessels, at)}
        subj = vessels[0].mmsi
        r = res[subj]
        d = EvidenceCard(subj, at, r.result, inputs_digest(r.source_refs)).to_dict()
        print("=" * 78)
        print(f"{name}  ({wid})   subject {subj}")
        print(f"  VERDICT {d['verdict']}  {d['posterior_db']:+.0f} dB  p={d['posterior_p']:.3f}  obs={d['observability']}")
        print(f"  {d['headline']}")
        print(f"  decision: {d['decision_row']}")
        for t in d["observations"] + d["inferences"] + d["hypotheses"]:
            print(f"    [{t['db']:+.0f}] {t['summary']}")
        print("  considered & rejected:")
        for h in d["considered_and_rejected"]:
            print(f"    - {h['key']}: {h['why']}")
        print("  limits: " + "; ".join(d["limits"]))
    print("=" * 78)
    print(f"weights {d['weights_hash']}  code v{d['code_version']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
