"use client";

import type { Ledger } from "@/lib/types";
import { db, pct } from "@/lib/format";

export default function LedgerTable({ ledger }: { ledger: Ledger }) {
  const clamped = (ledger.family_caps ?? []).filter((f) => f.clamped);
  const rejected = ledger.considered_and_rejected ?? [];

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
                  {t.family && (
                    <span style={{ color: "var(--muted)" }}> · {t.family}</span>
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
          {/* The terms above do not sum to the posterior when a family is
              capped. Show the correction as its own row rather than letting
              the arithmetic look wrong. */}
          {clamped.map((f) => (
            <tr key={f.family}>
              <td style={{ color: "var(--muted)" }}>
                {f.family} cap — {f.keys.length} correlated terms held to {db(f.cap)}
              </td>
              <td className="db">{db(f.applied_db - f.raw_db)}</td>
            </tr>
          ))}
          <tr className="total">
            <td>
              posterior · P(threat) = {pct(ledger.probability)}
            </td>
            <td className="db">{db(ledger.posterior_db)}</td>
          </tr>
        </tbody>
      </table>

      {clamped.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <div className="section-title">Correlated-term caps</div>
          <ul className="rationale">
            {clamped.map((f) => (
              <li key={f.family}>
                <strong>{f.family}</strong>: {db(f.raw_db)} → {db(f.applied_db)} (cap {db(f.cap)}).{" "}
                {f.why}
              </li>
            ))}
          </ul>
        </div>
      )}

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

      {rejected.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <div className="section-title">Considered and rejected</div>
          <ul className="rationale">
            {rejected.map((r, i) => (
              <li key={i}>
                {r.hypothesis}
                <div style={{ color: "var(--muted)" }}>rejected: {r.rejected_because}</div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {ledger.weights_hash && (
        <div style={{ color: "var(--muted)", fontSize: 11, marginBottom: 12 }}>
          weights {ledger.weights_version} · {ledger.weights_hash.slice(0, 26)}…
        </div>
      )}
    </>
  );
}
