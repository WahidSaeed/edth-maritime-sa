"use client";

import { useEffect, useState } from "react";
import { getEvidence } from "@/lib/api";
import CardViewer, { PdfIcon } from "./CardViewer";
import VerdictCard from "./VerdictCard";
import WhyList from "./WhyList";
import App6Summary from "./App6Summary";
import LedgerTable from "./LedgerTable";
import type { EvidenceResponse } from "@/lib/types";
import { actionLabel, clock, duration } from "@/lib/format";
import { INDICATOR_LABEL } from "@/lib/layers";
import { indicatorLabel } from "@/lib/verdict";

type View = "brief" | "full";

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
  const [viewing, setViewing] = useState(false);
  const [view, setView] = useState<View>("brief");

  useEffect(() => {
    setData(null);
    setErr(null);
    setViewing(false);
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
        <div className="brief-toggle" role="group" aria-label="Detail level">
          <button
            className={view === "brief" ? "active" : ""}
            aria-pressed={view === "brief"}
            onClick={() => setView("brief")}
          >
            Brief
          </button>
          <button
            className={view === "full" ? "active" : ""}
            aria-pressed={view === "full"}
            onClick={() => setView("full")}
          >
            Full record
          </button>
        </div>
        <button onClick={onClose}>Close</button>
      </div>
      <div className="body">
        {err && <div className="err">{err}</div>}
        {!data && !err && <div className="loading">Loading evidence…</div>}

        {data && c && view === "brief" && (
          <>
            <VerdictCard data={data} />

            {q && (
              <>
                <div className="section-title">Why we think this</div>
                <WhyList ledger={q.ledger} />
              </>
            )}

            {data.indicators.length > 1 && (
              <>
                <div className="section-title">All indicators</div>
                {data.indicators.map((ind, i) => (
                  <div key={i} className="ind-brief">
                    <strong>{indicatorLabel(ind.kind)}</strong>
                    <div style={{ color: "var(--muted)" }}>{ind.summary}</div>
                  </div>
                ))}
              </>
            )}

            {data.app6 && (
              <>
                <div className="section-title">NATO symbol (APP-6D)</div>
                <App6Summary app6={data.app6} />
              </>
            )}

            <div className="section-title">The full case, as a document</div>
            <button
              className="btn"
              onClick={() => setViewing(true)}
              title="The evidence card as a PDF, with a written brief above the ledger"
            >
              <PdfIcon /> View evidence card (PDF)
            </button>
          </>
        )}

        {data && c && view === "full" && (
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
              <dt>vessel class</dt>
              <dd>{c.vessel_class}</dd>
              {c.loa_m != null && (
                <>
                  <dt>length</dt>
                  <dd>
                    {c.loa_m.toFixed(0)} m
                    {c.loa_source ? ` · ${c.loa_source.replace(/_/g, " ")}` : ""}
                    {c.observed_loa_m != null
                      ? ` · observed ${c.observed_loa_m.toFixed(0)} m`
                      : ""}
                  </dd>
                </>
              )}
              {c.manifest && (
                <>
                  <dt>manifest</dt>
                  <dd>
                    {c.manifest.vessel_name} · {c.manifest.corridor_id} ·{" "}
                    {c.manifest.laden ? "laden" : "in ballast"} · crew {c.manifest.crew}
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
            {data.indicators.length === 0 && (
              <div style={{ color: "var(--muted)" }}>None.</div>
            )}
            {data.indicators.map((ind, i) => (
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

            {data.app6 && (
              <>
                <div className="section-title">APP-6D symbol</div>
                <App6Summary app6={data.app6} />
              </>
            )}

            <div className="section-title">Evidence card</div>
            <button className="btn" onClick={() => setViewing(true)}>
              <PdfIcon /> View evidence card (PDF)
            </button>
          </>
        )}
      </div>
      {viewing && (
        <CardViewer
          contactId={contactId}
          vesselName={c?.name}
          at={at ?? null}
          onClose={() => setViewing(false)}
        />
      )}
    </div>
  );
}
