export type Confirmation = "OPERATOR_CONFIRMED" | "OPERATOR_MOVED" | "OPERATOR_REJECTED";
export type DecisionAction = "ACCEPT_ALERT" | "MODIFY_ALERT" | "REJECT_ALERT" | "DEFER";

export type Scenario = {
  scenario_id: string;
  display_name: string;
  scenario_kind: string;
  reasoner_mode: string;
  optical_model: { runtime: string; model_id: string };
};

export type Run = {
  run_id: string;
  scenario_id: string;
  scenario_name: string;
  state: string;
  replay_runtime: string;
  rf_event: {
    event_id: string;
    band_label: string;
    bearing_center_deg: number;
    bearing_half_width_deg: number;
    confidence: number;
  };
  eo_detection: {
    detection_id: string;
    frame_id: string;
    bbox_pixels: [number, number, number, number];
    score: number;
    source_label: string;
    runtime: string;
  };
  ais_context: { health: string; reported_contact_count: number } | null;
  observation: {
    confirmation: Confirmation;
    waterline_pixel: [number, number] | null;
    bearing_deg: number | null;
    bearing_uncertainty_deg: number | null;
    range_status: string;
    range_min_m: number | null;
    range_max_m: number | null;
  } | null;
  assessment: {
    verdict: string;
    confidence_band: string;
    time_residual_s: number | null;
    bearing_residual_deg: number | null;
    positive_evidence: { kind: string; summary: string }[];
    contra_evidence: { kind: string; summary: string }[];
  } | null;
  explanation: { mode: string; summary: string; limitations: string[] } | null;
  decision: { action: DecisionAction; rationale: string } | null;
  alert: { title: string; body: string; severity: string; delivery_status: string } | null;
  evidence: { manifest_sha256: string; artifacts: { name: string; sha256: string }[] } | null;
};

const API_BASE = "/backend/api/v1";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body?.detail?.code || "REQUEST_FAILED");
  }
  return body as T;
}

export const edgeApi = {
  scenarios: () => request<{ scenarios: Scenario[] }>("/scenarios"),
  createRun: (scenario_id: string) =>
    request<Run>("/runs", { method: "POST", body: JSON.stringify({ scenario_id }) }),
  getRun: (runId: string) => request<Run>(`/runs/${encodeURIComponent(runId)}`),
  submitWaterline: (runId: string, confirmation: Confirmation, waterline_pixel: [number, number] | null) =>
    request<Run>(`/runs/${encodeURIComponent(runId)}/waterline`, {
      method: "POST",
      body: JSON.stringify({ confirmation, waterline_pixel }),
    }),
  recordDecision: (runId: string, action: DecisionAction, rationale: string) =>
    request<Run>(`/runs/${encodeURIComponent(runId)}/decision`, {
      method: "POST",
      body: JSON.stringify({ action, rationale }),
    }),
  verify: (runId: string) => request<{ verified: boolean; manifest_sha256: string }>(`/runs/${encodeURIComponent(runId)}/verify`, { method: "POST" }),
};
