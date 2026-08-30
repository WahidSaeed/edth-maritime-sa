"use client";

import { useState } from "react";
import type { App6Symbol } from "@/lib/types";
import { AMPLIFIER_LABEL } from "@/lib/verdict";

/**
 * The APP-6D symbol for the escalation path: the glyph and one plain line by
 * default, with the raw SIDC and the NATO amplifier fields folded away. The
 * SIDC only matters when someone is pasting it into another C2 system, so it
 * comes with a copy button rather than sitting on screen as noise.
 */
export default function App6Summary({ app6 }: { app6: App6Symbol }) {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  const plain = app6.designator
    .replace(" -- ", " — ")
    .replace(/^([A-Z]+) —/, (_m, id) => `${id[0]}${id.slice(1).toLowerCase()} —`);

  const copy = () => {
    navigator.clipboard?.writeText(app6.sidc).then(
      () => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      },
      () => undefined,
    );
  };

  return (
    <div>
      <div className="app6">
        <div className="app6-glyph" dangerouslySetInnerHTML={{ __html: app6.svg }} />
        <div className="app6-plain">NATO symbol: {plain}</div>
      </div>
      <details className="raw" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>NATO symbol details</summary>
        {open && (
          <div style={{ marginTop: 8 }}>
            <div className="app6-sidc">
              <code>{app6.sidc}</code>
              <button className="btn" onClick={copy}>
                {copied ? "Copied" : "Copy SIDC"}
              </button>
            </div>
            <dl className="kv" style={{ marginTop: 8 }}>
              {app6.amplifiers.map((a) => (
                <div key={a.field} style={{ display: "contents" }}>
                  <dt>
                    {AMPLIFIER_LABEL[a.field] ?? a.name}
                    <sup className="amp-letter">{a.field}</sup>
                  </dt>
                  <dd>{a.value}</dd>
                </div>
              ))}
            </dl>
          </div>
        )}
      </details>
    </div>
  );
}
