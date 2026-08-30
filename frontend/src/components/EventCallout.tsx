"use client";

import { useMemo } from "react";
import type { DemoDay, WatchScene } from "@/lib/types";

/**
 * What the demo month planted on the day now loaded, beside what the pipeline
 * actually made of it.
 *
 * The two halves are deliberately separate. The left is the *plan* -- the
 * anomaly scripted for this day and the action it was built to elicit -- and
 * comes from `GET /demo/schedule`. The right is the *verdict*, read out of the
 * scene the pipeline scored for this day.
 *
 * "Anomaly", not "suspicious": the chip names a departure from the expected
 * picture, which is an observation, while suspicion is a conclusion and belongs
 * to the verdict half. It also keeps the benign chip coherent -- an exculpatory
 * case is a real anomaly that turns out to have an innocent cause, and calling
 * the alerting case "suspicious" would make the two overlap rather than
 * partition. They are shown side by side rather than merged
 * because a headline asserted by the script and never produced by the ledger
 * would be the one thing this system exists not to do; if they ever disagree,
 * the operator should see the disagreement.
 *
 * On the sixteen nominal days it says so. A watch console that only ever speaks
 * when something is wrong teaches nothing about its own false-alarm rate.
 */

interface Props {
  day: DemoDay | null;
  scene: WatchScene | null;
  /** Opens the hull's ledger outright -- never a toggle, or the button
   *  would close the drawer it claims to open. */
  onOpen: (contactId: string) => void;
}

const ACTION_LABEL: Record<string, string> = {
  none: "no action",
  abstain: "abstain — defer to the watch officer",
  warn_master: "warn the master",
  hold_departure: "hold departure",
  reroute_in_corridor: "reroute inside the corridor",
  hazard_broadcast: "hazard broadcast",
  request_air_defence: "request air defence",
  task_escort: "task an escort",
  task_patrol: "task a patrol",
  generate_dossier: "generate a dossier",
};

const label = (a: string) => ACTION_LABEL[a] ?? a.replace(/_/g, " ");

export default function EventCallout({ day, scene, onOpen }: Props) {
  const headline = useMemo(() => {
    if (!scene) return null;
    const top = scene.queue[0] ?? null;
    if (top) return { item: top, alerted: true };
    const mon = scene.monitoring[0] ?? null;
    return mon ? { item: mon, alerted: false } : null;
  }, [scene]);

  const name = useMemo(() => {
    const id = headline?.item.contact_id;
    if (!id || !scene) return null;
    return scene.contacts.find((c) => c.contact_id === id)?.name ?? id;
  }, [headline, scene]);

  if (!day) return null;

  if (!day.vignette) {
    return (
      <div className="callout quiet">
        <div className="callout-head">
          <span className="callout-date">{day.date}</span>
          <span className="callout-chip quiet">NOMINAL</span>
        </div>
        <p className="callout-blurb">
          No anomaly here, and nothing fired. Sixteen of the thirty days are
          nominal — they are what the alert rate is measured against.
        </p>
      </div>
    );
  }

  return (
    <div className={`callout${day.exculpatory ? " exculpatory" : ""}`}>
      <div className="callout-head">
        <span className="callout-date">{day.date}</span>
        <span className={`callout-chip${day.exculpatory ? " quiet" : ""}`}>
          {day.exculpatory ? "ANOMALY — BENIGN" : "ANOMALY DETECTED"}
        </span>
      </div>
      <div className="callout-title">{day.title}</div>
      <p className="callout-blurb">{day.blurb}</p>

      <div className="callout-verdict">
        <span className="callout-k">verdict</span>
        {headline ? (
          <span className="callout-v">
            <b>{name}</b> — {label(headline.item.recommended_action)}
            <span className="callout-p">
              P={headline.item.p_threat.toFixed(2)} · {headline.item.posterior_db.toFixed(1)} dB
            </span>
          </span>
        ) : (
          <span className="callout-v muted">nothing raised</span>
        )}
      </div>

      {day.exculpatory && (
        <div className="callout-verdict">
          <span className="callout-k">queue</span>
          <span className="callout-v muted">
            empty — {scene?.monitoring.length ?? 0} contact
            {(scene?.monitoring.length ?? 0) === 1 ? "" : "s"} exculpated and monitored, not
            alerted on
          </span>
        </div>
      )}

      {headline && (
        <button className="callout-btn" onClick={() => onOpen(headline.item.contact_id)}>
          Open the evidence ledger →
        </button>
      )}
    </div>
  );
}
