"use client";

import { useState } from "react";
import type { Ledger } from "@/lib/types";
import { isEvidence, strength } from "@/lib/verdict";
import LedgerTable from "./LedgerTable";

/**
 * "Why we think this" -- the ledger, as a ranked plain-language list instead
 * of a deciban table. The table itself is still one click away under "Show the
 * calculation", verbatim, because it is the auditable artifact and several
 * design rules require its rows (the correlated-term cap especially) to stay
 * visible somewhere.
 */
export default function WhyList({ ledger }: { ledger: Ledger }) {
  const [showCalc, setShowCalc] = useState(false);

  const toward = ledger.terms
    .filter((t) => isEvidence(t) && t.delta_db > 0)
    .sort((a, b) => b.delta_db - a.delta_db);

  // "Points against" = negative terms + contra-evidence, deduped by name
  // (the exculpatory terms are listed in both places on the wire).
  const againstMap = new Map<string, { name: string; delta_db: number }>();
  for (const t of ledger.terms) {
    if (isEvidence(t) && t.delta_db < 0) againstMap.set(t.name, t);
  }
  for (const c of ledger.contra_evidence ?? []) againstMap.set(c.name, c);
  const against = [...againstMap.values()].sort((a, b) => a.delta_db - b.delta_db);

  const ruledOut = ledger.considered_and_rejected ?? [];

  const Dots = ({ n }: { n: number }) => (
    <span className="strength" aria-hidden="true">
      {[1, 2, 3, 4].map((i) => (
        <span key={i} className={i <= n ? "on" : ""} />
      ))}
    </span>
  );

  return (
    <div className="why">
      {toward.length > 0 && (
        <>
          <div className="why-head">Points toward a threat</div>
          <ul>
            {toward.map((t, i) => {
              const s = strength(t.delta_db);
              return (
                <li key={i}>
                  <Dots n={s.dots} />
                  <span>{t.name}</span>
                  {t.jam_immune && (
                    <span className="why-tag" title="Still holds inside a GPS-jamming area">
                      not explained by jamming
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}

      {against.length > 0 && (
        <>
          <div className="why-head">Points against</div>
          <ul>
            {against.map((t, i) => (
              <li key={`a${i}`}>
                <Dots n={strength(t.delta_db).dots} />
                <span>{t.name}</span>
              </li>
            ))}
          </ul>
        </>
      )}

      {ruledOut.length > 0 && (
        <>
          <div className="why-head">Alternatives we checked and ruled out</div>
          <ul>
            {ruledOut.map((r, i) => (
              <li key={i} className="why-ruled">
                <span>{r.hypothesis}</span>
                <span className="why-because">{r.rejected_because}</span>
              </li>
            ))}
          </ul>
        </>
      )}

      <details className="raw" open={showCalc} onToggle={(e) => setShowCalc(e.currentTarget.open)}>
        <summary>Show the calculation (decibans)</summary>
        {showCalc && (
          <div style={{ marginTop: 8 }}>
            <LedgerTable ledger={ledger} />
          </div>
        )}
      </details>
    </div>
  );
}
