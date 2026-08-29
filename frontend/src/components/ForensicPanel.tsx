"use client";

import { useEffect, useMemo, useState } from "react";
import { getForensic } from "@/lib/api";
import type { ForensicPackage } from "@/lib/types";
import { clock } from "@/lib/format";

export default function ForensicPanel() {
  const [pkg, setPkg] = useState<ForensicPackage | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [shape, setShape] = useState<string>("");
  const [exportDoc, setExportDoc] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    getForensic()
      .then(setPkg)
      .catch((e) => setErr((e as Error).message));
  }, []);

  useEffect(() => {
    if (!shape) {
      setExportDoc(null);
      return;
    }
    getForensic(shape)
      .then((r) => setExportDoc((r as any).document ?? r))
      .catch((e) => setErr((e as Error).message));
  }, [shape]);

  const p = pkg?.package;
  const inc = p?.incident;
  const gnss = p?.gnss_interference;

  const timeline = useMemo(
    () => (p?.indicator_timeline as any[] | undefined) ?? [],
    [p],
  );

  return (
    <div className="scroll">
      {err && <div className="err">{err}</div>}
      {!pkg && !err && <div className="loading">Assembling forensic package…</div>}
      {p && inc && (
        <>
          <div className="section-title">Incident</div>
          <dl className="kv">
            <dt>id</dt>
            <dd>{inc.incident_id}</dd>
            <dt>kind</dt>
            <dd>{inc.kind}</dd>
            <dt>time</dt>
            <dd>{clock(inc.t)}</dd>
            <dt>position</dt>
            <dd>
              {inc.pos[0].toFixed(4)}, {inc.pos[1].toFixed(4)}
            </dd>
            <dt>victim</dt>
            <dd>
              {inc.victim_name} ({inc.victim_mmsi})
            </dd>
          </dl>
          <div style={{ color: "var(--muted)", marginBottom: 10 }}>{inc.narrative}</div>

          <div className="section-title">Package contents</div>
          <dl className="kv">
            <dt>victim track</dt>
            <dd>{p.victim_track?.n_points ?? 0} points</dd>
            <dt>nearby contacts</dt>
            <dd>{(p.nearby_contacts as any[])?.length ?? 0}</dd>
            <dt>camera stills</dt>
            <dd>{(p.camera_stills as any[])?.length ?? 0}</dd>
            <dt>Sentinel-1</dt>
            <dd>{(p.sentinel1 as any[])?.length ?? 0} passes</dd>
            <dt>NAVTEX in force</dt>
            <dd>{(p.navtex_in_force as any[])?.length ?? 0}</dd>
            <dt>indicator timeline</dt>
            <dd>{timeline.length}</dd>
            <dt>raw evidence</dt>
            <dd>{Object.keys(p.raw_evidence_hashes ?? {}).length} hashed items</dd>
            <dt>signature</dt>
            <dd style={{ color: pkg!.signature_valid ? "var(--ok)" : "var(--crit)" }}>
              {pkg!.signature_valid ? "valid" : "INVALID"}
            </dd>
          </dl>

          {gnss && (
            <>
              <div className="section-title">GNSS interference at incident</div>
              <dl className="kv">
                <dt>mean / var</dt>
                <dd>
                  {gnss.mean} / {gnss.variance}
                </dd>
                <dt>verdict</dt>
                <dd>
                  {gnss.present ? "present" : gnss.unknown ? "unknown" : "none"}
                </dd>
              </dl>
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

          <div className="section-title">Statement of limits</div>
          <ul className="rationale">
            {(p.limits as string[]).map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>

          <div className="section-title">Export shape</div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 8 }}>
            {["", ...(pkg!.exports ?? [])].map((s) => (
              <button
                key={s || "none"}
                className={shape === s ? "active" : ""}
                onClick={() => setShape(s)}
              >
                {s || "summary"}
              </button>
            ))}
          </div>
          {exportDoc && <pre className="card">{JSON.stringify(exportDoc, null, 2)}</pre>}
        </>
      )}
    </div>
  );
}
