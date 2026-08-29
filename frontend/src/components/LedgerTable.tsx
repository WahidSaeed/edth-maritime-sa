"use client";

import type { Ledger } from "@/lib/types";
import { db, pct } from "@/lib/format";

export default function LedgerTable({ ledger }: { ledger: Ledger }) {
  return (
    <>
      <table className="ledger">
        <thead>
          <tr>
            <th>Evidence term</th>
            <th className="db">Δ</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td style={{ color: "var(--muted)" }}>
              prior — {ledger.hypothesis}
            </td>
            <td className="db">{db(ledger.prior_db)}</td>
          </tr>
          {ledger.terms.map((t, i) => {
            const discounted =
              t.requires_interference && !ledger.interference_present && t.kind === "incriminating";
            return (
              <tr key={i}>
                <td>
                  {t.name}
                  {t.jam_immune && t.kind === "incriminating" && (
                    <span className="tag-immune"> · jam-immune</span>
                  )}
                  {discounted && (
                    <span style={{ color: "var(--muted)" }}> · discounted (denial active)</span>
                  )}
                </td>
                <td
                  className={`db ${t.delta_db > 0 ? "pos" : t.delta_db < 0 ? "neg" : ""}`}
                >
                  {db(t.delta_db)}
                </td>
              </tr>
            );
          })}
          <tr className="total">
            <td>
              posterior · P(threat) = {pct(ledger.probability)}
            </td>
            <td className="db">{db(ledger.posterior_db)}</td>
          </tr>
        </tbody>
      </table>
      {ledger.contra_evidence.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <div className="section-title">Contra-evidence (exculpatory)</div>
          <ul className="rationale">
            {ledger.contra_evidence.map((c, i) => (
              <li key={i}>
                {c.name}: {db(c.delta_db)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}
