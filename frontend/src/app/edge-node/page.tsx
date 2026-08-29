"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { edgeApi, type Confirmation, type DecisionAction, type Run, type Scenario } from "@/lib/edge-api";

const confirmationLabels: Record<Confirmation, string> = {
  OPERATOR_CONFIRMED: "Confirm proposal",
  OPERATOR_MOVED: "Confirm moved waterline",
  OPERATOR_REJECTED: "Reject proposal",
};

export default function EdgeNodePage() {
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [scenarioId, setScenarioId] = useState("scenario-a-01");
  const [run, setRun] = useState<Run | null>(null);
  const [pixel, setPixel] = useState<[number, number]>([920, 470]);
  const [rationale, setRationale] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [verified, setVerified] = useState<boolean | null>(null);

  useEffect(() => {
    edgeApi.scenarios().then((body) => setScenarios(body.scenarios)).catch((err: Error) => setError(err.message));
  }, []);

  async function runAction(action: () => Promise<Run>) {
    setBusy(true);
    setError(null);
    setVerified(null);
    try {
      setRun(await action());
    } catch (err) {
      setError(err instanceof Error ? err.message : "REQUEST_FAILED");
    } finally {
      setBusy(false);
    }
  }

  function launch() {
    void runAction(() => edgeApi.createRun(scenarioId));
  }

  function confirm(confirmation: Confirmation) {
    if (!run) return;
    const selectedPixel = confirmation === "OPERATOR_REJECTED" ? null : pixel;
    void runAction(() => edgeApi.submitWaterline(run.run_id, confirmation, selectedPixel));
  }

  function decide(action: DecisionAction) {
    if (!run || !rationale.trim()) {
      setError("A rationale is required before recording a decision.");
      return;
    }
    void runAction(() => edgeApi.recordDecision(run.run_id, action, rationale.trim()));
  }

  function verify() {
    if (!run) return;
    setBusy(true);
    setError(null);
    void edgeApi
      .verify(run.run_id)
      .then((body) => setVerified(body.verified))
      .catch((err: Error) => setError(err.message))
      .finally(() => setBusy(false));
  }

  const canConfirm = run?.state === "WAITING_FOR_CONFIRMATION";
  const canDecide = run?.state === "WAITING_FOR_DECISION";

  return (
    <main className="edge-page" aria-labelledby="edge-title">
      <header className="edge-header">
        <div>
          <p className="edge-kicker">LOCAL EDGE NODE / HUMAN AUTHORITY</p>
          <h1 id="edge-title">RF → EO contact review</h1>
          <p className="edge-subtitle">Bounded replay assessment. Evidence is stored locally; no dispatch is available.</p>
        </div>
        <Link className="edge-back" href="/">Back to watch console</Link>
      </header>

      <div className="edge-layout">
        <section className="edge-card edge-launch" aria-labelledby="launch-title">
          <p className="edge-kicker">01 / REPLAY</p>
          <h2 id="launch-title">Select a closed scenario</h2>
          <label htmlFor="scenario">Scenario</label>
          <select id="scenario" value={scenarioId} onChange={(event) => setScenarioId(event.target.value)} disabled={busy || Boolean(run)}>
            {scenarios.map((scenario) => <option key={scenario.scenario_id} value={scenario.scenario_id}>{scenario.display_name}</option>)}
            {!scenarios.length && <option value="scenario-a-01">scenario-a-01</option>}
          </select>
          <button className="edge-primary" onClick={launch} disabled={busy || Boolean(run)}>{busy && !run ? "Loading…" : "Start replay"}</button>
          {run && <p className="edge-note">Run <code>{run.run_id}</code> · runtime <strong>{run.replay_runtime}</strong></p>}
        </section>

        <section className="edge-card" aria-labelledby="signals-title">
          <p className="edge-kicker">02 / SIGNALS</p>
          <h2 id="signals-title">RF and optical proposal</h2>
          {run ? (
            <dl className="edge-kv">
              <dt>RF event</dt><dd>{run.rf_event.band_label} · {run.rf_event.bearing_center_deg.toFixed(1)}° ± {run.rf_event.bearing_half_width_deg.toFixed(1)}°</dd>
              <dt>EO proposal</dt><dd>{run.eo_detection.detection_id} · score {run.eo_detection.score.toFixed(2)}</dd>
              <dt>AIS context</dt><dd className={run.ais_context?.health === "USABLE" ? "edge-good" : "edge-warn"}>{run.ais_context?.health || "UNAVAILABLE"}</dd>
              <dt>Source</dt><dd>SIMULATED / REPLAYED_MODEL_OUTPUT</dd>
            </dl>
          ) : <p className="edge-muted">Start a replay to load the RF event and EO proposal.</p>}
        </section>

        <section className="edge-card edge-confirm" aria-labelledby="confirm-title">
          <p className="edge-kicker">03 / CONFIRMATION</p>
          <h2 id="confirm-title">Set the waterline</h2>
          <p className="edge-muted">Coordinates are pixels in the replay frame. Range stays unavailable when the point is near the horizon.</p>
          <div className="edge-pixel-grid">
            <label htmlFor="pixel-x">X pixel<input id="pixel-x" type="number" min="0" value={pixel[0]} disabled={!canConfirm || busy} onChange={(event) => setPixel([Number(event.target.value), pixel[1]])} /></label>
            <label htmlFor="pixel-y">Y pixel<input id="pixel-y" type="number" min="0" value={pixel[1]} disabled={!canConfirm || busy} onChange={(event) => setPixel([pixel[0], Number(event.target.value)])} /></label>
          </div>
          <div className="edge-actions">
            {(Object.keys(confirmationLabels) as Confirmation[]).map((action) => <button key={action} onClick={() => confirm(action)} disabled={!canConfirm || busy} className={action === "OPERATOR_REJECTED" ? "edge-danger" : ""}>{confirmationLabels[action]}</button>)}
          </div>
        </section>

        <section className="edge-card" aria-labelledby="assessment-title">
          <p className="edge-kicker">04 / ASSESSMENT</p>
          <h2 id="assessment-title">Fusion result</h2>
          {run?.assessment ? <>
            <div className={`edge-verdict edge-${run.assessment.verdict.toLowerCase()}`}>{run.assessment.verdict}</div>
            <dl className="edge-kv"><dt>Confidence</dt><dd>{run.assessment.confidence_band}</dd><dt>Time residual</dt><dd>{run.assessment.time_residual_s ?? "—"} s</dd><dt>Bearing residual</dt><dd>{run.assessment.bearing_residual_deg ?? "—"}°</dd></dl>
            {run.observation && <dl className="edge-kv edge-derived"><dt>Derived bearing</dt><dd>{run.observation.bearing_deg === null ? "—" : `${run.observation.bearing_deg.toFixed(2)}° ± ${run.observation.bearing_uncertainty_deg?.toFixed(2)}°`}</dd><dt>Range</dt><dd>{run.observation.range_status === "INTERVAL_AVAILABLE" ? `${run.observation.range_min_m}–${run.observation.range_max_m} m` : "UNAVAILABLE"}</dd></dl>}
            {run.explanation && <div className="edge-explanation"><strong>{run.explanation.mode}</strong><p>{run.explanation.summary}</p><ul>{run.explanation.limitations.map((item) => <li key={item}>{item}</li>)}</ul></div>}
          </> : <p className="edge-muted">Confirmation is required before fusion.</p>}
        </section>

        <section className="edge-card edge-decision" aria-labelledby="decision-title">
          <p className="edge-kicker">05 / HUMAN DECISION</p>
          <h2 id="decision-title">Record the operator outcome</h2>
          <label htmlFor="rationale">Rationale<textarea id="rationale" rows={3} maxLength={500} value={rationale} disabled={!canDecide || busy} onChange={(event) => setRationale(event.target.value)} placeholder="Why should this be accepted, modified, rejected, or deferred?" /></label>
          <div className="edge-actions"><button className="edge-primary" onClick={() => decide("ACCEPT_ALERT")} disabled={!canDecide || busy}>Accept alert</button><button onClick={() => decide("MODIFY_ALERT")} disabled={!canDecide || busy}>Modify alert</button><button onClick={() => decide("DEFER")} disabled={!canDecide || busy}>Defer</button><button className="edge-danger" onClick={() => decide("REJECT_ALERT")} disabled={!canDecide || busy}>Reject</button></div>
          {run?.alert && <p className="edge-alert">Stored only · {run.alert.severity} · no external delivery</p>}
          {run?.state === "COMPLETED_NO_ALERT" && <p className="edge-good">Decision recorded. No alert was created.</p>}
          {run?.evidence && <button className="edge-verify" onClick={verify} disabled={busy}>{busy ? "Checking…" : "Verify evidence digest"}</button>}
          {verified !== null && <p className={verified ? "edge-good" : "edge-danger-text"}>{verified ? "Evidence verified" : "Evidence mismatch"}</p>}
        </section>
      </div>
      {error && <p className="edge-error" role="alert">Request failed: {error}</p>}
    </main>
  );
}
