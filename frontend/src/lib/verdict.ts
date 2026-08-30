// Plain-language layer over the pipeline's output.
//
// The pipeline speaks in decibans, posteriors and correlated-term caps because
// its job is to be auditable. An operator opening the drawer needs the same
// facts in five seconds of reading: what is this, how sure are we, what do I
// do, why, and what would change our mind. This module does that translation
// and nothing else -- every number it hides is still one disclosure away in
// the "Full record" view.

import type { EvidenceResponse, LedgerTerm, QueueItem } from "./types";
import { INDICATOR_LABEL } from "./layers";

// ---------------------------------------------------------------------------
// confidence -- probability -> words + a 0..4 level for a bar
// ---------------------------------------------------------------------------

export interface Confidence {
  label: string;
  level: 0 | 1 | 2 | 3 | 4;
}

export function confidence(probability: number): Confidence {
  if (probability < 0.1) return { label: "Very low", level: 0 };
  if (probability < 0.3) return { label: "Low", level: 1 };
  if (probability < 0.6) return { label: "Moderate", level: 2 };
  if (probability < 0.85) return { label: "High", level: 3 };
  return { label: "Very high", level: 4 };
}

// ---------------------------------------------------------------------------
// recommended action -- slug -> imperative phrase
// ---------------------------------------------------------------------------

export const ACTION_LABEL: Record<string, string> = {
  none: "No action needed",
  warn_master: "Warn the master",
  hold_departure: "Hold the departure",
  reroute_in_corridor: "Reroute within the corridor",
  hazard_broadcast: "Broadcast a hazard warning",
  request_air_defence: "Request air defence",
  task_escort: "Task an escort",
  task_patrol: "Task a patrol",
  generate_dossier: "Build an evidence dossier",
  abstain: "Hold — not enough to act yet",
};

export function actionLabel(action: string): string {
  return ACTION_LABEL[action] ?? action.replace(/_/g, " ");
}

// ---------------------------------------------------------------------------
// deadlines -- seconds -> "Act within ~9 min" / "No hard deadline"
// ---------------------------------------------------------------------------

export function plainDeadline(seconds: number | null | undefined): string {
  if (seconds == null) return "No hard deadline";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `Act within ~${s} s`;
  if (s < 5400) return `Act within ~${Math.round(s / 60)} min`;
  return `Act within ~${(s / 3600).toFixed(1)} h`;
}

// ---------------------------------------------------------------------------
// evidence terms -- dB weight -> strength words + 0..4 dots
// ---------------------------------------------------------------------------

export interface Strength {
  label: "decisive" | "strong" | "moderate" | "slight";
  dots: 1 | 2 | 3 | 4;
}

export function strength(deltaDb: number): Strength {
  const m = Math.abs(deltaDb);
  if (m >= 10) return { label: "decisive", dots: 4 };
  if (m >= 5) return { label: "strong", dots: 3 };
  if (m >= 2) return { label: "moderate", dots: 2 };
  return { label: "slight", dots: 1 };
}

/** A term that carried 0 dB is an observation for the record, not evidence. */
export function isEvidence(t: LedgerTerm): boolean {
  return t.kind !== "observation" && Math.abs(t.delta_db) >= 0.05;
}

// ---------------------------------------------------------------------------
// the one-line "what is this"
// ---------------------------------------------------------------------------

/** The headline sentence: the primary indicator's own summary, else a fallback
 *  from the queue verdict. */
export function headline(data: EvidenceResponse): string {
  const ind = data.indicators.find((i) => !i.hazard_only) ?? data.indicators[0];
  if (ind) return ind.summary;
  const q = data.queue_item;
  if (q && q.abstain) return "Flagged for a closer look — the evidence is not yet conclusive.";
  if (q) return "Ranked for attention on the watch queue.";
  return "No indicators — the system is not flagging this contact.";
}

export function indicatorLabel(kind: string): string {
  return INDICATOR_LABEL[kind] ?? kind.replace(/_/g, " ");
}

// ---------------------------------------------------------------------------
// "what's at stake" -- consequence_class is already people+hulls English,
// just tidy the casing for a sentence.
// ---------------------------------------------------------------------------

export function stakes(q: QueueItem | null): string | null {
  if (!q?.consequence_class || q.consequence_class === "unknown") return null;
  const s = q.consequence_class;
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// ---------------------------------------------------------------------------
// APP-6D amplifier field letters -> plain labels
// ---------------------------------------------------------------------------

export const AMPLIFIER_LABEL: Record<string, string> = {
  T: "Name",
  T1: "MMSI / IMO",
  V: "Type",
  W: "Last reported",
  Y: "Position",
  Z: "Speed",
  Q: "Course",
  H: "Notes",
  J: "Source reliability",
};
