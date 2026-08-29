"use client";

import { useEffect, useState } from "react";
import { cardPdfUrl, getEvidence } from "@/lib/api";
import type { EvidenceResponse } from "@/lib/types";
import { actionLabel, clock, duration, pct } from "@/lib/format";
import { INDICATOR_LABEL } from "@/lib/layers";
import LedgerTable from "./LedgerTable";

export default function EvidenceDrawer({
  contactId,
  at,
  onClose,
}: {
  contactId: string;
  /** Window this evidence belongs to; must match the map's window. */
  at?: number | null;
  onClose: () => void;
}) {
  const [data, setData] = useState<EvidenceResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setData(null);
    setErr(null);
    getEvidence(contactId, at ?? null)
      .then(setData)
      .catch((e) => setErr((e as Error).message));
  }, [contactId, at]);

  const c = data?.contact;
  const q = data?.queue_item;

  return (
    <div className="drawer">
      <div className="hd">
        <h2>{c?.name || contactId}</h2>
        <a
          className="btn"
          href={cardPdfUrl(contactId, at ?? null)}
          download
          title="Download this operator card as a PDF"
        >
          PDF
        </a>
        <button onClick={onClose}>Close</button>
      </div>
      <div className="body">
        {err && <div className="err">{err}</div>}
        {!data && !err && <div className="loading">Loading evidence…</div>}
        {c && (
          <>
            <dl className="kv">
              <dt>contact id</dt>
              <dd>{c.contact_id}</dd>
              <dt>kind</dt>
              <dd>{c.kind}</dd>
              {c.mmsi && (
                <>
                  <dt>MMSI / IMO</dt>
                  <dd>
                    {c.mmsi} {c.imo ? `/ ${c.imo}` : ""}
                  </dd>
                </>
              )}
              <dt>cooperative</dt>
              <dd>
                {String(c.is_cooperative)}
                {c.is_manifested ? ` · manifested (${c.manifest?.matched_on})` : ""}
              </dd>
              {c.last_pos && (
                <>
                  <dt>last fix</dt>
                  <dd>
                    {c.last_pos[0].toFixed(4)}, {c.last_pos[1].toFixed(4)} · SOG{" "}
                    {(c.last_sog_kn ?? 0).toFixed(1)} kn · COG {(c.last_cog_deg ?? 0).toFixed(0)}°
                  </dd>
                </>
              )}
              <dt>night / vis</dt>
              <dd>
                {String(c.night)} · {c.visibility.toFixed(2)}
              </dd>
              {c.notes.length > 0 && (
                <>
                  <dt>notes</dt>
                  <dd>{c.notes.join("; ")}</dd>
                </>
              )}
            </dl>

            <div className="section-title">Indicators</div>
            {data!.indicators.length === 0 && (
              <div style={{ color: "var(--muted)" }}>None.</div>
            )}
            {data!.indicators.map((ind, i) => (
              <div key={i} style={{ marginBottom: 8 }}>
                <div>
                  <strong>{INDICATOR_LABEL[ind.kind] ?? ind.kind}</strong>
                  {ind.seconds_to_deadline != null && (
                    <span className="badge crit" style={{ marginLeft: 6 }}>
                      T-{duration(ind.seconds_to_deadline)}
                    </span>
                  )}
                </div>
                <div style={{ color: "var(--muted)" }}>{ind.summary}</div>
                <div style={{ color: "var(--muted)", fontSize: 11 }}>
                  → {actionLabel(ind.recommended_action)} · {ind.consequence_class}
                </div>
              </div>
            ))}

            {q && (
              <>
                <div className="section-title">Evidence ledger</div>
                <LedgerTable ledger={q.ledger} />

                <div className="section-title">Queue decision</div>
                <dl className="kv">
                  <dt>rank</dt>
                  <dd>{q.rank || "—"}</dd>
                  <dt>priority</dt>
                  <dd>{q.priority.toFixed(3)}</dd>
                  <dt>action</dt>
                  <dd>
                    {actionLabel(q.recommended_action)}
                    {q.abstain ? " · ABSTAIN" : ""}
                    {!q.action_feasible ? " · infeasible" : ""}
                  </dd>
                  <dt>consequence</dt>
                  <dd>{q.consequence_class}</dd>
                  {q.deadline_t != null && (
                    <>
                      <dt>deadline</dt>
                      <dd>
                        {clock(q.deadline_t)} · slack {duration(q.slack_s)}
                      </dd>
                    </>
                  )}
                  {q.exposed.length > 0 && (
                    <>
                      <dt>exposed</dt>
                      <dd>{q.exposed.join(", ")}</dd>
                    </>
                  )}
                  {q.interference_present && (
                    <>
                      <dt>environment</dt>
                      <dd>inside an active GNSS-denial region</dd>
                    </>
                  )}
                </dl>
                <ul className="rationale">
                  {q.rationale.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </>
            )}

            <div className="section-title">Operator card (raw)</div>
            <pre className="card">{data!.card_text}</pre>
          </>
        )}
      </div>
    </div>
  );
}
