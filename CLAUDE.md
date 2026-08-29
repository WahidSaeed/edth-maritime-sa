# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Maritime situational awareness for the Black Sea / Odesa approaches (EDTH Hamburg
challenge #02). A Python core (`maritime_sa/`) that ranks contacts of concern and
builds forensic evidence packages, plus a Next.js + MapLibre console (`frontend/`)
over its FastAPI surface.

`maritime-sa-build-plan.md` and `maritime-sa-tech.md` are the specification. Code
comments cite them by section (§4F, Section 5, …); when changing scoring, gap
classification, spoof/jam discrimination or prioritisation, read the cited section
first — the numbers and the four-way classifications come from there, not from
tuning.

## Commands

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"          # dev == live connectors + pytest
```

Python core:

```bash
maritime-sa demo                          # seeded scenario: watch queue + verdicts
maritime-sa demo --cards AIS-271000999    # evidence card for named contacts
maritime-sa demo --live --listen 2m       # live feeds (needs AISSTREAM_API_KEY)
maritime-sa demo --at 2026-03-14T02:00Z   # archived window from the replay store
maritime-sa record --for 30m              # append live AIS to the replay store
maritime-sa sources [--at WHEN]           # what each layer can currently reach
maritime-sa forensic --export underwriter # also: imo | sanctions | prosecutor
maritime-sa retro                         # precision@5, lead time, Brier
maritime-sa serve                         # FastAPI on :8000, /docs
```

Tests (`pytest -q` is the configured default via `addopts`):

```bash
pytest                                    # whole suite
pytest tests/test_spoofing.py             # one file
pytest tests/test_tracks.py::test_name    # one test
pytest -m "not network"                   # skip the two live-API tests in test_sources.py
```

Frontend (`cd frontend`, `npm install`):

```bash
npm run dev        # :3000, proxies /backend/* to MARITIME_API_URL (default :8000)
npm run typecheck  # tsc --noEmit
npm run lint
```

There is no Python linter/formatter configured — match surrounding style.

Both services together: `docker compose up --build` (`data/` mounted read-only).

## Environment

Copy `.env.example` to `.env`. The ones that change behaviour most:

- `MARITIME_SCENE_SOURCE` = `synthetic` (default, offline) | `live` | `archive`,
  with `MARITIME_SCENE_AT` / `MARITIME_SCENE_WINDOW` / `MARITIME_SCENE_LISTEN`.
  This is the single switch deciding where positions come from; there is no code
  path that mixes them.
- `MARITIME_CACHE_DIR` — points **inside the repo** (`./data/cache`) on purpose:
  recorded AIS days and archived HTTP responses are committed, which is what makes
  `demo --at` reproducible with no key and no network. For host runs it must be
  absolute or the CLI must run from the repo root.
- `AISSTREAM_API_KEY`, `GFW_API_TOKEN` (both free), `MARITIME_MANIFEST`.

## Architecture

Ingest → tracks → fusion → ledger → queue, assembled in `pipeline.run_watch`:

- **`scenario.py`** builds a `Scene` three ways with one shape:
  `build_watch_scene()` (seeded, offline, and the labelled set `retro.py` scores
  against), `build_live_scene()`, `build_archive_scene(at)`. The latter two both go
  through `build_real_scene(window)`, which picks each layer's live or archive
  connector off `window.is_live`.
- **`sources/`** — one module per layer, each taking a `Window` and returning
  `(data, SourceReport)` or raising `SourceUnavailable`. AIS live is
  `aisstream.py` (WebSocket); AIS archive is `ais_store.py`, a day-partitioned
  NDJSON store of what this system previously recorded — no free API serves
  historical Black Sea AIS, so the archive is a replay of our own feed.
- **`scene.py`** — `Scene` is the in-memory state for one evaluation instant
  (tracks, contacts, manifest, geofences, interference and environment fields,
  cameras, assets, ports).
- **`tracks.py`** — `TrackEngine`, and the four-way gap classification
  (receiver-coverage / slot-collision / defensive-silence / unexplained). Only
  `unexplained` is an indicator.
- **`spoofing.py` + `interference.py`** — spoof-vs-jam discrimination: causal
  jam/spoof table, neighbourhood binomial LLR, synthetic-track fingerprints,
  range-free bearing-rate test.
- **`detectors.py`** — behaviour detectors, each returning `Indicator`s carrying
  ledger terms and a *protective* `ActionClass`.
- **`ledger.py`** — every score is a sum of separable log-likelihood ratios in
  decibans, each with `provenance` back to a raw record. Exculpatory evidence is
  a negative term; `TermKind.OBSERVATION` carries 0 dB and exists for the report.
  Never replace this with a weighted flag sum or a fitted model.
- **`prioritisation.py`** — deadline scheduling with a feasibility gate, a
  restraint term, and an explicit abstain class.
- **`forensic.py`** — signed decomposable package, four export shapes.
- **`api.py`** — FastAPI. Scenes are built lazily and cached (LRU of 8, requested
  instants bucketed to 60 s) because a build + pipeline run costs ~0.9 s.
- **`webmap.py`** — the only place `Scene`/`WatchResult` becomes GeoJSON for the
  console. Frontend map layers read the property names it emits.

Frontend: `useWatchScene` fetches through `lib/api.ts` → the Next rewrite
`/backend/*` → FastAPI (the browser never calls the API directly). `lib/layers.ts`
holds every MapLibre layer definition and the size/colour expressions;
`lib/shipIcons.ts` draws the per-class × per-status hull icons to canvas at load.

## Invariants that are easy to break

- **No ML, no engagement, no intent.** Rule-based and simple statistics only. The
  system classifies and prioritises; every recommendation names a protective
  action. Do not add firing solutions, cueing outside the protective
  `ActionClass` set, or intent assertions.
- **A degraded layer is never backfilled with synthetic data.** A real scene with
  AIS down reports zero contacts and says why in `Provenance` / `GET /provenance`.
  "Absence of evidence" is the named failure mode — a thin real picture must never
  pass for a complete simulated one. This extends to the UI: the scrubber hatches
  unrecorded days rather than drawing a continuous bar.
- **The manifest is never reconstructed from AIS.** The cooperative source is the
  declared transit manifest; AIS is the noisy, partly adversarial secondary.
  Deriving one from the other collapses the design (and would exonerate an
  identity thief — see the README's replay finding).
- **Dark ≠ suspicious.** Defensive silence is classified as such, not flagged.
- **Scrubbing moves ships, not verdicts.** Queue, ledger and cards are computed at
  window build and are not recomputed per playhead step; the UI says
  "verdicts as at window end" instead of pairing a stale verdict with a moved ship.
- **Naming an instant always replays the store** (`Window(replay=True)`), even
  inside the live horizon — otherwise scrubbing back re-opens the live stream and
  labels now as then.
- **Normalisation traps**, each converted in exactly one place and unit-tested:
  AIS UTC-second 60–63 is the EPFS confessing GNSS trouble, not a timestamp
  (losing it breaks the exculpatory path); AIS in-band "no data" sentinels
  (SOG 102.3, COG 360, heading 511, ROT ±128); Open-Meteo currents are
  oceanographic (towards) while wind is meteorological (from).
- **gpsjam is derived from ADS-B integrity** — feed it to the `adsb` contribution
  of `InterferenceField` only, never also to `prior`, or one observation is
  double-counted across two terms assumed independent.
