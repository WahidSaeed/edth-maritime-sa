# TRUSTLINE — Maritime Track Integrity Engine

Answers one question about every vessel in the AOI: **can I trust what this ship
is telling me about itself — and if not, is that the environment's fault or the
ship's?** Not threat detection. Not targeting. A **track integrity layer**.

Full spec: [`../project-build.md`](../project-build.md).

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -e "backend[geo,dev]"

.venv/bin/python -m pytest backend/tests -q                        # 64 tests
cd backend
../.venv/bin/python -m trustline.validation.harness                # retro-validation JSON
../.venv/bin/python -m uvicorn trustline.api.app:app --port 8000   # → http://localhost:8000
```

Everything runs with `NETWORK_MODE=offline` (default) and no outbound
connectivity (P6). `FEATHERLESS_API_KEY` enables the bounded LLM; `LIVE=1` +
`AISSTREAM_API_KEY` enables the live feed. The system is fully functional without
either.

## The four demo scenarios (§16)

Buttons in the UI, or `POST /api/replay/load?scenario=…`:

| Scenario | Subject verdict | What it shows |
|---|---|---|
| `regional` | `ENV_DEGRADED` | 14/31 peers show the same GNSS degradation → not the vessel's fault. `ISOLATED_ANOMALY` appears in *considered and rejected* with the number that killed it. |
| `fabricated` | `POSITION_FABRICATED` +25 dB | Peers clean, interference low, sub-noise jitter, **camera bearing-rate contradiction at z=6.3**. |
| `contradiction` | `ABSTAIN` | Regional interference active *but* character reads synthetic — the system declines to guess. |
| `benign` | `TRUSTED`, 0 accusations | The system correctly stays quiet. |

Hit ▶ (1×/10×/60×) to scrub the window and watch verdicts change; red ticks on
the timeline mark verdict transitions.

## Real AIS (optional — the four scenarios need no external data)

Recorded windows are **not committed** (the NOAA day-zip is ~290 MB). Rebuild the
calibration window in one command; it appears as a `golden:…` button in the UI:

```bash
cd backend
../.venv/bin/python -m trustline.adapters.marine_cadastre \
    --date 2023-12-15 --bbox 40.30,-74.30,40.80,-73.65 \
    --start 2023-12-15T14:00:00 --hours 3 --window-id noaa-ny-harbor
# → 34,629 messages / 323 vessels, NY Harbor. Downloads + caches the day-zip.
```

NOAA Marine Cadastre is **calibration only** — wrong sea, right format. It is
tagged `provenance: calibration` and kept out of every validation claim (§2.5.1).
For live Black Sea AIS set `LIVE=1` + `AISSTREAM_API_KEY`.

## What's real vs. simulated (`/about/provenance`)

- **Real:** all the mathematics (implausibility, character, neighborhood, ledger),
  gap classification, identity validation, the camera bearing-rate geometry, the
  replay scrubber, the retro-validation, the UI.
- **Simulated:** the AIS stream in every scenario, the coastal camera feed,
  injected spoof cases, the transit manifest (`synthetic:uspa_public`).
- **Unavailable, stated as such:** satellite AIS, coastal radar, the real caravan
  manifest, live SAR tasking.

## Principles enforced by tests

- **P1 no ML in any decision path** — `test_boundaries.py` asserts `integrity/`
  and `tracks/` never import `adapters.featherless` / `ultralytics`, and that no
  module outside `adapters/` imports a network library.
- **P2 decomposable** — every verdict is a sum of named `EvidenceTerm`s in decibans.
- **P3 exculpatory evidence is first-class** — `considered_and_rejected` is a
  required non-empty card field; serialization raises if empty.
- **P4 blind ≠ clear** — missing interference → `confidence=0`, never `index=0.0`;
  a blind camera → `BLIND`/`ABSTAIN`, never `TRUSTED`.
- **P5 replayable** — server-authoritative clock; scrubbing backwards gives
  identical verdicts (`test_replay_determinism_forwards_equals_backwards`);
  `evidence_weights.yaml` hash on every verdict.
- **P6 degrades offline** — `docker-compose.offline.yml` (`network_mode: none`).

## Calibration note

The character classifier's synthetic-motion tests (sub-noise jitter, constant
delta, grid quantization, circle) only apply to a vessel that is **underway**
(SOG ≥ 2 kn, moved ≥ 300 m) **and** observed on a **high-rate feed** (≤ 20 s
between fixes). A moored ship legitimately has near-zero jitter; a decimated feed
makes clean autopilot legs look "too regular". Without these guards, real
Marine-Cadastre data flags ~30% of normal harbour traffic as spoofers.

## Layout

```
config/            evidence_weights.yaml (hashed into verdicts), thresholds.yaml, aoi.yaml,
                   manifest.yaml (synthetic transit declarations), sources.yaml
backend/trustline/
  geo.py           pure geodesy
  models.py        Fix / AisMessage / Track / Gap / ManifestEntry / InterferenceState
  ingest/          normalize (raw AIS -> AisMessage), manifest (synthetic transit table)
  tracks/          kinematics, gap classifier (T4a manifested / T4b inferred), builder
  environment/     interference layer, coverage model, density
  integrity/       implausibility, character (+calibration guards), neighborhood, identity, discriminator
  vision/          geometry, association, bearing-rate cross-check, visibility, synthetic camera
  evidence/        ledger (decibans + family caps), terms, card
  adapters/        base (offline/record/live), featherless, aisstream, marine_cadastre, gfw, gpsjam, navtex, copernicus
  replay/          server-authoritative clock, golden-window loader
  validation/      scenarios, retro-validation harness, incidents.yaml
  stubs/           §9.5 Protocol/ABC — defined, not implemented
  pipeline.py      messages + timestamp -> per-vessel verdicts
  api/             FastAPI app + world + single-file SVG frontend
backend/tests/     64 tests — property + golden-case + boundary + camera + pipeline + adapter
```

## §14 — what actual fielding would additionally require

Independent LLR calibration against a large labelled corpus; a false-positive
budget chosen by the end user; authenticated multi-user access + per-operator
audit; signed reproducible builds + SBOM; a data-retention policy; an adversarial
review (coordinated multi-hull spoofing defeats §6.4 — documented); surveyed
camera ground truth; human-factors testing measuring alert fatigue.
