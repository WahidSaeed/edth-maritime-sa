import type {
  DemoSchedule,
  EvidenceResponse,
  ForensicPackage,
  InterferenceSample,
  ReplayCoverage,
  SceneGeo,
  TracksGeo,
  WatchScene,
} from "./types";
import type { FeatureCollection } from "geojson";

// All requests go through the Next rewrite in next.config.mjs.
const BASE = "/backend";

/**
 * `at` is the instant a scene is requested for, in epoch seconds.
 *
 * Omitting it means "the scene this deployment is configured for" -- the live
 * window, or the seeded scenario. Passing it asks for an archived window
 * ending there, replayed from the recorded store. Every call that reads scene
 * state takes it, and the console passes the same value to all of them: a map
 * drawn at one instant beside an evidence card computed at another is worse
 * than either alone.
 */
export type At = number | null;

const withAt = (at: At, extra?: string): string => {
  const parts = [at === null ? null : `at=${at}`, extra ?? null].filter(Boolean);
  return parts.length ? `?${parts.join("&")}` : "";
};

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${path} -> ${res.status} ${res.statusText}`);
  return (await res.json()) as T;
}

export const getWatchScene = (at: At = null) => get<WatchScene>(`/watch/scene${withAt(at)}`);
export const getSceneGeo = (at: At = null) => get<SceneGeo>(`/scene/geo${withAt(at)}`);
export const getInterferenceField = (at: At = null) =>
  get<FeatureCollection>(`/interference/field${withAt(at)}`);
export const getTracks = (at: At = null) => get<TracksGeo>(`/tracks${withAt(at)}`);
export const getReplayCoverage = () => get<ReplayCoverage>("/replay/coverage");
/** The demo month's plan. 409s unless MARITIME_SCENE_SOURCE=month. */
export const getDemoSchedule = () => get<DemoSchedule>("/demo/schedule");
export const getEvidence = (contactId: string, at: At = null) =>
  get<EvidenceResponse>(`/contacts/${encodeURIComponent(contactId)}/evidence${withAt(at)}`);
export const getTrack = (contactId: string, at: At = null) =>
  get<FeatureCollection>(`/contacts/${encodeURIComponent(contactId)}/track${withAt(at)}`);
export const probeInterference = (lat: number, lon: number, at: At = null) =>
  get<InterferenceSample>(`/interference${withAt(at, `lat=${lat}&lon=${lon}`)}`);

/**
 * The evidence card as a PDF, for escalation off the console.
 *
 * A URL rather than a fetch: the browser's own download machinery honours the
 * `Content-Disposition` filename the API sets, which carries the scene
 * instant. Rebuilding that name here would be a second place for it to drift
 * from the window the card was actually computed in.
 *
 * Served inline by default so the viewer can render it in a frame;
 * `download` flips the API to `attachment` for the save button.
 */
export const cardPdfUrl = (contactId: string, at: At = null, download = false) =>
  `${BASE}/contacts/${encodeURIComponent(contactId)}/evidence.pdf${withAt(
    at,
    download ? "download=1" : undefined,
  )}`;

/** One forensic export shape as a report PDF. Inline to view, attachment to save. */
export const forensicPdfUrl = (shape: string, download = false) =>
  `${BASE}/forensic/incident.pdf?export=${encodeURIComponent(shape)}${
    download ? "&download=1" : ""
  }`;

export async function getForensic(exportShape?: string): Promise<ForensicPackage> {
  const q = exportShape ? `?export=${encodeURIComponent(exportShape)}` : "";
  const res = await fetch(`${BASE}/forensic/incident${q}`, { method: "POST", cache: "no-store" });
  if (!res.ok) throw new Error(`/forensic/incident -> ${res.status}`);
  return (await res.json()) as ForensicPackage;
}
