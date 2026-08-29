import type {
  EvidenceResponse,
  ForensicPackage,
  InterferenceSample,
  SceneGeo,
  WatchScene,
} from "./types";
import type { FeatureCollection } from "geojson";

// All requests go through the Next rewrite in next.config.mjs.
const BASE = "/backend";

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${path} -> ${res.status} ${res.statusText}`);
  return (await res.json()) as T;
}

export const getWatchScene = () => get<WatchScene>("/watch/scene");
export const getSceneGeo = () => get<SceneGeo>("/scene/geo");
export const getInterferenceField = () => get<FeatureCollection>("/interference/field");
export const getEvidence = (contactId: string) =>
  get<EvidenceResponse>(`/contacts/${encodeURIComponent(contactId)}/evidence`);
export const getTrack = (contactId: string) =>
  get<FeatureCollection>(`/contacts/${encodeURIComponent(contactId)}/track`);
export const probeInterference = (lat: number, lon: number) =>
  get<InterferenceSample>(`/interference?lat=${lat}&lon=${lon}`);

export async function getForensic(exportShape?: string): Promise<ForensicPackage> {
  const q = exportShape ? `?export=${encodeURIComponent(exportShape)}` : "";
  const res = await fetch(`${BASE}/forensic/incident${q}`, { method: "POST", cache: "no-store" });
  if (!res.ok) throw new Error(`/forensic/incident -> ${res.status}`);
  return (await res.json()) as ForensicPackage;
}
