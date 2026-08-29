"use client";

import { STATUS_COLOR, ZONE_COLOR } from "@/lib/layers";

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
  return (
    <div className="legend">
      <h3>Contacts</h3>
      {CONTACT_ROWS.map(([k, label]) => (
        <div className="row" key={k}>
          <span className="swatch" style={{ background: STATUS_COLOR[k] }} />
          {label}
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
