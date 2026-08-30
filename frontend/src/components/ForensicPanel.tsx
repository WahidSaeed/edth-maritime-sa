"use client";

import { useEffect, useMemo, useState } from "react";
import { forensicPdfUrl, getForensic } from "@/lib/api";
import CardViewer, { PdfIcon } from "./CardViewer";
import type { ForensicPackage } from "@/lib/types";
import { clock } from "@/lib/format";

/** Audience-led names + one line on what each shape is for. */
const SHAPE: Record<string, { title: string; blurb: string }> = {
  summary: {
    title: "Duty-commander summary",
    blurb: "Findings and limits, without the raw record.",
  },
  underwriter: {
    title: "War-risk underwriter",
    blurb: "What makes a premium or a claim defensible (P&I / war-risk).",
  },
  imo: {
    title: "IMO casualty report",
    blurb: "The shape a flag state and the IMO expect for a casualty.",
  },
  sanctions: {
    title: "Sanctions designation support",
    blurb: "Identity, behaviour, and what is only inference.",
  },
  prosecutor: {
    title: "Prosecutor's full record",
    blurb: "Everything, with chain of custody and the signature over it.",
  },
};

const INCIDENT_KIND: Record<string, string> = {
  gnss_identity_theft: "AIS identity theft",
  gnss_spoofing: "GPS position spoofing",
  gnss_denial: "GPS denial (jamming)",
  strike: "Strike",
  collision: "Collision",
  grounding: "Grounding",
};

function kindLabel(k: string): string {
  const s = INCIDENT_KIND[k] ?? k.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export default function ForensicPanel() {
  const [pkg, setPkg] = useState<ForensicPackage | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [shape, setShape] = useState<string>("summary");
  const [viewing, setViewing] = useState(false);
  const [exportDoc, setExportDoc] = useState<Record<string, unknown> | null>(null);
  const [rawOpen, setRawOpen] = useState(false);

  useEffect(() => {
    getForensic()
      .then(setPkg)
      .catch((e) => setErr((e as Error).message));
  }, []);

  useEffect(() => {
    if (!shape || !rawOpen) {
      setExportDoc(null);
      return;
    }
    getForensic(shape)
      .then((r) => setExportDoc((r as any).document ?? r))
      .catch((e) => setErr((e as Error).message));
  }, [shape, rawOpen]);

  const p = pkg?.package;
  const inc = p?.incident;
  const gnss = p?.gnss_interference;

  const timeline = useMemo(
    () => (p?.indicator_timeline as any[] | undefined) ?? [],
    [p],
  );

  // "What's in this package", as one human sentence.
  const contents = useMemo(() => {
    if (!p) return [];
    const bits: string[] = [];
    const pts = p.victim_track?.n_points ?? 0;
    if (pts) bits.push(`the victim's track (${pts} fixes)`);
    const near = (p.nearby_contacts as any[])?.length ?? 0;
    if (near) bits.push(`${near} nearby vessel${near === 1 ? "" : "s"}`);
    const stills = (p.camera_stills as any[])?.length ?? 0;
    if (stills) bits.push(`${stills} camera still${stills === 1 ? "" : "s"}`);
    const s1 = (p.sentinel1 as any[])?.length ?? 0;
    if (s1) bits.push(`${s1} Sentinel-1 radar pass${s1 === 1 ? "" : "es"}`);
    const nav = (p.navtex_in_force as any[])?.length ?? 0;
    if (nav) bits.push(`${nav} NAVTEX warning${nav === 1 ? "" : "s"} in force`);
    if (timeline.length) bits.push(`a ${timeline.length}-step indicator timeline`);
    return bits;
  }, [p, timeline]);

  const gnssLine = gnss
    ? gnss.present
      ? "Confirmed present at the incident location."
      : gnss.unknown
        ? "Could not be established at the incident location."
        : "No GPS interference detected at the incident location."
    : null;

  return (
    <div className="scroll">
      {err && <div className="err">{err}</div>}
      {!pkg && !err && <div className="loading">Assembling forensic package…</div>}
      {p && inc && (
        <>
          <div className="section-title">Incident</div>
          <p className="fx-headline">
            {kindLabel(inc.kind)} affecting <strong>{inc.victim_name}</strong>{" "}
            (MMSI {inc.victim_mmsi}), {clock(inc.t)} at {inc.pos[0].toFixed(3)},{" "}
            {inc.pos[1].toFixed(3)}.
          </p>
          <p style={{ color: "var(--muted)", marginBottom: 10 }}>{inc.narrative}</p>

          <div className="fx-chips">
            <span
              className={`chip ${pkg!.signature_valid ? "chip--ok" : "chip--bad"}`}
              title="The package is signed; any edit after signing would break the signature."
            >
              {pkg!.signature_valid ? "✓ Tamper-evident" : "✗ Signature invalid"}
            </span>
            <span className="chip" title="Every raw record is hashed into the package.">
              {Object.keys(p.raw_evidence_hashes ?? {}).length} records hashed
            </span>
          </div>

          {contents.length > 0 && (
            <>
              <div className="section-title">What&rsquo;s in this package</div>
              <p>{contents.join(" · ")}.</p>
            </>
          )}

          {gnssLine && (
            <>
              <div className="section-title">GPS interference at the scene</div>
              <p>{gnssLine}</p>
            </>
          )}

          {(p.navtex_in_force as any[])?.length > 0 && (
            <>
              <div className="section-title">NAVTEX in force</div>
              {(p.navtex_in_force as any[]).map((z, i) => (
                <div key={i} style={{ marginBottom: 6 }}>
                  <strong>{z.name}</strong>
                  <div style={{ color: "var(--muted)", fontSize: 11 }}>{z.text}</div>
                </div>
              ))}
            </>
          )}

          <div className="section-title">What this package does not establish</div>
          <ul className="rationale">
            {(p.limits as string[]).map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>

          <div className="section-title">Generate a report</div>
          <div className="fx-shapes">
            {(pkg!.exports ?? []).map((s) => (
              <button
                key={s}
                className={shape === s ? "active" : ""}
                onClick={() => setShape(s)}
                title={SHAPE[s]?.blurb ?? s}
              >
                {SHAPE[s]?.title ?? s}
              </button>
            ))}
          </div>
          <div style={{ color: "var(--muted)", fontSize: 12, margin: "8px 0 10px" }}>
            {SHAPE[shape]?.blurb ?? ""}
          </div>
          <button className="btn" onClick={() => setViewing(true)} disabled={!shape}>
            <PdfIcon /> Generate {SHAPE[shape]?.title ?? shape} (PDF)
          </button>

          <details className="raw" onToggle={(e) => setRawOpen(e.currentTarget.open)}>
            <summary>Raw export payload (JSON) — for auditors</summary>
            {exportDoc ? (
              <pre className="card">{JSON.stringify(exportDoc, null, 2)}</pre>
            ) : (
              <div className="loading">Fetching the {shape} export…</div>
            )}
          </details>
        </>
      )}
      {viewing && (
        <CardViewer
          heading={`${SHAPE[shape]?.title ?? shape} — ${inc?.incident_id ?? "incident"}`}
          viewUrl={forensicPdfUrl(shape)}
          saveUrl={forensicPdfUrl(shape, true)}
          onClose={() => setViewing(false)}
        />
      )}
    </div>
  );
}
