"use client";

import { useEffect, useState } from "react";

import { STATUS_COLOR, ZONE_COLOR } from "@/lib/layers";
import {
  APP6_IDENTITIES,
  app6IconDataUrl,
  LEGEND_CLASSES,
  shipIconDataUrl,
} from "@/lib/shipIcons";

const APP6_ROWS: Record<string, string> = {
  pending: "Pending — no identity yet (bearing-only, fused track)",
  unknown: "Unknown — detected, not associated to a cooperative identity",
  neutral: "Neutral — cooperative: on the manifest or a trusted AIS identity",
  suspect: "Suspect — on the dispatch queue (contact of concern)",
};

const CONTACT_ROWS: [string, string][] = [
  ["queue-critical", "Queue · time-critical"],
  ["queue", "Queue · actionable"],
  ["monitoring", "Monitoring (no action pending)"],
  ["suppressed", "Suppressed (gated / restrained)"],
  ["none", "No indicator"],
];

const ZONE_ROWS: [string, string][] = [
  ["mine_danger", "Mine danger area"],
  ["navtex_warning", "NAVTEX warning"],
  ["anchorage", "Anchorage"],
  ["platform_exclusion", "Platform exclusion"],
  ["port_approach", "Port approach"],
];

export default function Legend() {
  // Icons are canvas-drawn, so they can only be built once we are in the
  // browser; on the SSR pass the rows render without their swatch.
  const [icons, setIcons] = useState<Record<string, string>>({});
  const [app6, setApp6] = useState<Record<string, string>>({});
  useEffect(() => {
    const out: Record<string, string> = {};
    for (const { c, loa } of LEGEND_CLASSES) {
      // same compressed length ramp the map uses, so the legend shows the
      // real size ordering rather than a flat row of equal icons
      const scale = c === "unknown" ? 0.62 : 0.42 + Math.min(loa, 300) / 430;
      const url = shipIconDataUrl(c, "#c8d0dc", scale);
      if (url) out[c] = url;
    }
    setIcons(out);
    const frames: Record<string, string> = {};
    for (const id of APP6_IDENTITIES) {
      const url = app6IconDataUrl(id);
      if (url) frames[id] = url;
    }
    setApp6(frames);
  }, []);

  return (
    <div className="legend">
      <h3>Vessel class &amp; size</h3>
      {LEGEND_CLASSES.map(({ c, label, loa }) => (
        <div className="row" key={c}>
          <span className="ship-swatch">
            {icons[c] ? <img src={icons[c]} alt="" /> : null}
          </span>
          {label}
          {loa > 0 ? <span className="dim"> ~{loa} m</span> : null}
        </div>
      ))}
      <div className="row dim" style={{ marginTop: 2 }}>
        Icon size follows length overall; bow points along COG.
      </div>

      <h3 style={{ marginTop: 10 }}>Queue status (icon colour)</h3>
      {CONTACT_ROWS.map(([k, label]) => (
        <div className="row" key={k}>
          <span className="swatch" style={{ background: STATUS_COLOR[k] }} />
          {label}
        </div>
      ))}
      <h3 style={{ marginTop: 10 }}>APP-6D identity (frame view)</h3>
      {APP6_IDENTITIES.map((id) => (
        <div className="row" key={id}>
          <span className="ship-swatch">
            {app6[id] ? <img src={app6[id]} alt="" /> : null}
          </span>
          {APP6_ROWS[id]}
        </div>
      ))}

      <h3 style={{ marginTop: 10 }}>Zones</h3>
      {ZONE_ROWS.map(([k, label]) => (
        <div className="row" key={k}>
          <span className="swatch" style={{ background: ZONE_COLOR[k] }} />
          {label}
        </div>
      ))}
      <div className="row" style={{ marginTop: 6, color: "var(--muted)" }}>
        Dashed blue = declared corridor · red hatch = GNSS denial · ◆ protected asset · ▲ camera
      </div>
    </div>
  );
}
