"use client";

import type { EvidenceResponse } from "@/lib/types";
import {
  actionLabel,
  confidence,
  headline,
  indicatorLabel,
  plainDeadline,
  stakes,
} from "@/lib/verdict";

/**
 * The headline an operator reads first: what this is, how sure we are, and
 * what to do about it. Everything below it in the drawer is the "why".
 */
export default function VerdictCard({ data }: { data: EvidenceResponse }) {
  const q = data.queue_item;
  const prob = q?.p_threat ?? data.queue_item?.ledger.probability ?? 0;
  const conf = confidence(prob);
  const primary =
    data.indicators.find((i) => !i.hazard_only) ?? data.indicators[0] ?? null;
  const action = q?.recommended_action ?? primary?.recommended_action ?? null;
  const whatIsAtStake = stakes(q);
  const deadlineS = q?.seconds_to_deadline ?? primary?.seconds_to_deadline ?? null;
  const onQueue = data.contact.status === "queue";

  return (
    <div className={`verdict verdict--${onQueue ? "alert" : data.contact.status}`}>
      {primary && (
        <div className="verdict-kind">{indicatorLabel(primary.kind)}</div>
      )}
      <p className="verdict-line">{headline(data)}</p>

      <div className="verdict-conf">
        <span className="verdict-conf-label">Confidence: {conf.label}</span>
        <span className="confbar" aria-hidden="true">
          {[0, 1, 2, 3, 4].map((i) => (
            <span key={i} className={i <= conf.level ? "on" : ""} />
          ))}
        </span>
      </div>

      {action && (
        <div className="verdict-action">
          <div className="verdict-action-do">{actionLabel(action)}</div>
          {whatIsAtStake && (
            <div className="verdict-action-why">What&rsquo;s at stake: {whatIsAtStake}</div>
          )}
          <div className="verdict-action-when">{plainDeadline(deadlineS)}</div>
          {q?.abstain && (
            <div className="verdict-action-why">
              Not enough to act on yet — the recommendation is to keep watching.
            </div>
          )}
          {q && !q.action_feasible && !q.abstain && (
            <div className="verdict-action-why">
              Note: this action may not be feasible in the time available.
            </div>
          )}
        </div>
      )}
    </div>
  );
}
