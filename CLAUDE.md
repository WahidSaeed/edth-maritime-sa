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
maritime-sa demo --cards AIS-271000999 --card-pdf out/   # the same cards, as PDFs
maritime-sa demo --live --listen 2m       # live feeds (needs AISSTREAM_API_KEY)
maritime-sa demo --at 2026-03-14T02:00Z   # archived window from the replay store
maritime-sa record --for 30m              # append live AIS to the replay store
maritime-sa sources [--at WHEN]           # what each layer can currently reach
maritime-sa forensic --export underwriter # also: imo | sanctions | prosecutor
maritime-sa retro                         # precision@5, lead time, Brier
maritime-sa retro --month                 # the same over all 30 days of the demo month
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

- `MARITIME_SCENE_SOURCE` = `month` (the 30-day demo, what `docker compose up`
  serves) | `synthetic` (the single seeded window, default in code) | `live` |
  `archive`,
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
- **`month.py`** — the 30-day demo month, built on `scenario.py`'s helpers. A
  seeded draw puts one of fourteen vignettes on each of fourteen distinct days
  and leaves sixteen quiet; each day is its own window, built and scored at
  that day's end, so a verdict belongs to a day rather than to the month. The
  sixteen quiet days are load-bearing — they are the denominator
  `retro --month` measures the false-alarm rate against. `build_watch_scene()`
  is untouched by it and stays the labelled set for `retro`.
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
  Never replace this with a weighted flag sum or a fitted model. Terms also
  carry a `key` into the weight table and a `RejectedHypothesis` list; see the
  two entries below.
- **`weights.py` + `evidence_weights.yaml`** — every dB constant, out of the
  call sites and into one reviewable file whose sha256 is stamped on every
  ledger, card and forensic package. Correlated keys are grouped into
  *families* whose summed contribution is clamped to a cap **before** it enters
  the posterior, because summing LLRs assumes independence and several of ours
  are readings of one underlying fact. A term with an unknown key raises rather
  than scoring 0 dB. Set `MARITIME_EVIDENCE_WEIGHTS` to score against a
  different table; the hash follows the file, which is the point.
- **`prioritisation.py`** — deadline scheduling with a feasibility gate, a
  restraint term, and an explicit abstain class.
- **`forensic.py`** — signed decomposable package, four export shapes.
  `to_dict()` raises `EmptyEvidenceError` unless the package carries a
  statement of limits and either contra-evidence or a considered-and-rejected
  hypothesis. `_victim_rejections` builds the latter only from alternatives the
  held data actually tested.
- **`api.py`** — FastAPI. Scenes are built lazily and cached (LRU of 8, requested
  instants bucketed to 60 s) because a build + pipeline run costs ~0.9 s. Builds
  are serialised on one lock and `/healthz` never triggers one: an aborted
  request does not stop the build it started, so unguarded cold misses stack
  under the GIL and a container probe can thrash the process it is testing.
- **`webmap.py`** — the only place `Scene`/`WatchResult` becomes GeoJSON for the
  console. Frontend map layers read the property names it emits.
- **`pdfcard.py`** — the operator card as a PDF, for escalation off the
  console (`GET /contacts/{id}/evidence.pdf`, `demo --card-pdf`). A
  dependency-free PDF 1.4 writer over the base-14 Courier face: no wheel in
  the offline install path, no font embedding, and monospace keeps the ASCII
  ledger table aligned. The body is `evidence_card()`'s own text verbatim —
  see the invariant below.

Frontend: `useWatchScene` fetches through `lib/api.ts` → the proxy route
`app/backend/[...path]/route.ts` → FastAPI (the browser never calls the API
directly). That proxy is a route handler, not a `rewrites()` entry, because a
rewrite destination is frozen into the standalone build and would ignore the
container's `MARITIME_API_URL`. `lib/layers.ts` holds every MapLibre layer
definition and the size/colour expressions; `lib/shipIcons.ts` draws the
per-class × per-status hull icons to canvas at load.

## Invariants that are easy to break

`tests/test_boundaries.py` enforces the first four of these by walking the AST
and by round-tripping the schemas. If you are about to argue with one of them,
read that file first — the failure message says what the rule is protecting.

- **No ML, no engagement, no intent.** Rule-based and simple statistics only. The
  system classifies and prioritises; every recommendation names a protective
  action. Do not add firing solutions, cueing outside the protective
  `ActionClass` set, or intent assertions.
- **Only `sources/` may reach the network.** That boundary is what lets the
  seeded scenario, the pipeline and the whole suite run with no key and no
  connectivity.
- **An accusation must show what it ruled out.** A ledger carrying positive
  evidence refuses to serialise with an empty `considered_and_rejected`, and a
  rejection must carry the *number* that killed the hypothesis, not just its
  name. Populate them from tests you actually ran: `Gap.rejected_hypotheses()`
  and `GnssAssessment.rejected`. A test that could not run belongs in `limits`
  instead — an untestable hull is not an exonerated one.
- **Correlated terms are capped, and the cap is rendered.** The clamp appears
  as its own row in the card and the ledger table, because a discount that
  shrank silently between the term list and the total is what destroys a
  witness.
- **An export re-renders nothing.** `pdfcard.py` paginates
  `evidence_card()`'s string; it does not rebuild the ledger from
  `queue_item`. A second renderer is a second chance to disagree with the
  first, and the disagreement that matters is the one above — a clamp row or
  a `considered_and_rejected` entry present on screen and missing from the
  document someone escalates with. Any future export shape inherits the card,
  not a copy of its logic.
- **Synthetic-motion tests only apply to a hull that is underway on a
  high-rate feed** (`UNDERWAY_MIN_SOG_KN`, `UNDERWAY_MIN_DISPLACEMENT_M`,
  `HIGH_RATE_MAX_MEDIAN_DT_S` in `spoofing.py`). A moored ship legitimately has
  near-zero jitter and a decimated feed makes a clean autopilot leg look too
  regular; without the guards roughly a third of ordinary harbour traffic reads
  as spoofed. A guard that trips routes to *not applicable*, never to *clean*.
  The one contradiction the guards must not swallow — reporting an underway
  speed from a position that has not moved — is scored directly as
  `REPORTED_MOTION_FROZEN`, before the guards run.
- **Scenery must not trip a real check.** Three ways the demo month's traffic
  can, all found by running hulls for 24 h rather than 6: a hull that steams
  out and back ends where it started, and `REPORTED_MOTION_FROZEN` compares
  first fix to last over the contiguous run, so round trips read as "reports
  12 kn, has moved 0 m" — background traffic makes one-way passages along its
  own declared lane, which also stops it wandering off-corridor; nothing on
  AIS may exceed 20 kn, where `_duplicate_mmsi_positions` starts reading one
  hull as two transmitters; and an interference observation is stamped with
  the instant it was made, so `_interference_field` takes its span (a field
  laid over one window samples as *unknown* everywhere else on the clock).
  The fix is always to make the scenery honest, never to soften the check.
- **Kinematic checks never straddle an AIS gap.** `_contiguous_run` trims to the
  observed stretch; measuring first-to-last across a silence measures the
  silence, which the gap classifier already scores.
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
