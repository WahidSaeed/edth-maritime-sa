// Shapes returned by the maritime_sa FastAPI service. Kept deliberately
// loose where the Python side is a free-form dict (ledger, provenance).

import type { FeatureCollection } from "geojson";

export type ContactStatus = "queue" | "monitoring" | "suppressed" | "none";

export interface LedgerTerm {
  name: string;
  /** Key into evidence_weights.yaml. Null for a term whose dB is computed. */
  key: string | null;
  /** Correlated-term family, if this key belongs to one. */
  family: string | null;
  delta_db: number;
  kind: "incriminating" | "exculpatory" | "observation";
  jam_immune: boolean;
  requires_interference: boolean;
  provenance: Record<string, unknown>;
}

/** An innocent (or accusatory) explanation that was tested and did not hold. */
export interface RejectedHypothesis {
  hypothesis: string;
  rejected_because: string;
  provenance: Record<string, unknown>;
}

/**
 * One correlated family's contribution, before and after its cap. Rendered
 * whenever `clamped` is true: a discount that shrank between the term list and
 * the total has to be visible, or the table does not add up on screen.
 */
export interface FamilyCap {
  family: string;
  keys: string[];
  raw_db: number;
  applied_db: number;
  cap: number;
  clamped: boolean;
  why: string;
}

export interface Ledger {
  contact_id: string;
  hypothesis: string;
  prior_db: number;
  terms: LedgerTerm[];
  interference_present: boolean;
  posterior_db: number;
  probability: number;
  contra_evidence: { name: string; delta_db: number }[];
  considered_and_rejected: RejectedHypothesis[];
  family_caps: FamilyCap[];
  /** Which weight set produced these numbers. */
  weights_version: string;
  weights_hash: string;
}

export interface QueueItem {
  contact_id: string;
  rank: number;
  priority: number;
  p_threat: number;
  posterior_db: number;
  time_critical: boolean;
  deadline_t: number | null;
  seconds_to_deadline: number | null;
  slack_s: number | null;
  action_feasible: boolean;
  recommended_action: string;
  consequence_class: string;
  abstain: boolean;
  indicator_kinds: string[];
  exposed: string[];
  rationale: string[];
  interference_present: boolean;
  ledger: Ledger;
}

export interface ManifestMatch {
  transit_id: string;
  vessel_name: string;
  matched_on: string;
  confidence: number;
  master_contactable: boolean;
  corridor_id: string;
  laden: boolean;
  crew: number;
}

export interface Contact {
  contact_id: string;
  kind: string;
  last_t: number;
  last_pos: [number, number] | null; // [lat, lon]
  last_sog_kn: number | null;
  last_cog_deg: number | null;
  mmsi: number | null;
  imo: number | null;
  name: string | null;
  observed_loa_m: number | null;
  vessel_class: string;             // maritime_sa.ais.VesselClass
  loa_m: number | null;             // best available length overall, metres
  loa_source: "observed" | "ais_static" | "manifest" | "nominal_for_class" | null;
  is_manifested: boolean;
  is_cooperative: boolean;
  associated_ais: boolean;
  night: boolean;
  visibility: number;
  manifest: ManifestMatch | null;
  n_unexplained_gaps: number;
  notes: string[];
  // added by /watch/scene
  status: ContactStatus;
  queue: QueueItem | null;
  indicator_kinds: string[];
  gnss: Record<string, unknown> | null;
  has_track: boolean;
}

export interface WatchScene {
  now: number;
  aoi: string;
  contacts: Contact[];
  queue: QueueItem[];
  monitoring: QueueItem[];
  suppressed: QueueItem[];
}

export interface EvidenceResponse {
  contact: Contact;
  queue_item: QueueItem | null;
  gnss: Record<string, unknown> | null;
  indicators: {
    kind: string;
    summary: string;
    recommended_action: string;
    consequence_class: string;
    seconds_to_deadline: number | null;
    hazard_only: boolean;
    terms: LedgerTerm[];
  }[];
  app6: App6Symbol;
  card_text: string;
}

export interface App6Symbol {
  sidc: string;
  designator: string;
  standard_identity: string;
  symbol_set: string;
  entity_code: string;
  entity_label: string;
  amplifiers: { field: string; name: string; value: string }[];
  svg: string;
}

export interface InterferenceSample {
  mean: number;
  variance: number;
  present: boolean;
  unknown: boolean;
  contributions: Record<string, number>;
}

export type SceneGeo = FeatureCollection & {
  properties?: { aoi: string; now: number; focus_bbox: [number, number, number, number] | null };
};

export interface ForensicPackage {
  package: Record<string, any>;
  signature_valid: boolean;
  exports: string[];
}

// ---- replay / time scrubber -------------------------------------------------

/** One recorded day in the AIS replay store, with its true extent. */
export interface ReplayDay {
  day: string;
  t0: number;
  t1: number;
  positions: number;
  statics: number;
  mmsis: number;
  /** Demo month only: the vignette planted on this day, if any. */
  vignette?: string | null;
  title?: string | null;
}

/** One day of the synthetic demo month, from `GET /demo/schedule`. */
export interface DemoDay {
  index: number;
  date: string;
  t0: number;
  t1: number;
  vignette: string | null;
  title: string | null;
  blurb: string | null;
  /** The action the vignette is built to elicit; "none" for the quiet cases. */
  expect: string | null;
  /** True when the demonstration is that nothing fires. */
  exculpatory: boolean;
}

export interface DemoSchedule {
  t0: number;
  t1: number;
  day_s: number;
  days: DemoDay[];
  n_vignettes: number;
  n_quiet: number;
}

/**
 * What `GET /replay/coverage` reports. `days` are islands, not a continuous
 * range: the store holds only what the system heard, so the scrubber draws
 * the gaps between them rather than interpolating across.
 */
export interface ReplayCoverage {
  store: string;
  days: ReplayDay[];
  t0: number | null;
  t1: number | null;
  positions: number;
  window_s: number;
  live: number;
  scene_source: "synthetic" | "live" | "archive" | string;
}

/** Properties on a `layer: "track"` feature from `/tracks`. */
export interface TrackProps {
  layer: "track";
  contact_id: string;
  mmsi: number | null;
  name: string | null;
  n_points: number;
  times: number[];
  t_start: number | null;
  t_end: number | null;
  cogs: (number | null)[];
  derived_cogs: (number | null)[];
  sources: string[];
}

export type TracksGeo = FeatureCollection & {
  properties?: { now: number; t_start: number | null; t_end: number | null };
};
