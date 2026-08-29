"use client";

import type { InterferenceSample } from "@/lib/types";
import { pct } from "@/lib/format";

export default function InterferenceProbe({
  probe,
}: {
  probe: { lat: number; lon: number; sample: InterferenceSample } | null;
}) {
  if (!probe) {
    return (
      <div className="probe">
        <h3>GNSS interference probe</h3>
        <div style={{ color: "var(--muted)" }}>Click open water to sample I(x, t).</div>
      </div>
    );
  }
  const { sample } = probe;
  const cls = sample.present ? "present" : sample.unknown ? "unknown" : "";
  const verdict = sample.present
    ? "DENIAL PRESENT"
    : sample.unknown
      ? "UNKNOWN (sparse data)"
      : "no denial detected";
  return (
    <div className={`probe ${cls}`}>
      <h3>GNSS interference probe</h3>
      <div className="big">{pct(sample.mean)}</div>
      <div>{verdict}</div>
      <div style={{ color: "var(--muted)", marginTop: 4 }}>
        var {sample.variance.toFixed(3)} · {probe.lat.toFixed(3)}, {probe.lon.toFixed(3)}
      </div>
      <div style={{ color: "var(--muted)", marginTop: 4, fontSize: 10.5 }}>
        {Object.entries(sample.contributions)
          .map(([k, v]) => `${k} ${pct(v)}`)
          .join(" · ")}
      </div>
    </div>
  );
}
