# Maritime SA — Black Sea

Reference implementation of the build plan in `maritime-sa-build-plan.md`
(EDTH Hamburg challenge #02, reframed from the Baltic cable case to the
Ukrainian maritime corridor). Pure Python, rule‑based + simple statistics,
no ML, no API keys, runs offline.

> The tool **classifies and prioritises**. It does not engage, cue weapons,
> generate firing solutions, or assert intent. Every recommendation names a
> *protective* action (build plan §11).

## What it does

Two modes over one data model:

- **Watch mode** — fuse coastal EO/thermal, the declared transit manifest,
  and a degraded/adversarial AIS picture into a **ranked queue of contacts of
  concern**, each with an evidence card: track, indicators, an
  additive‑decibel confidence ledger, and the *cheapest sufficient*
  protective action.
- **Forensic mode** — on an incident, assemble a **signed, decomposable
  evidence package** (victim track with gap provenance, nearby contacts, GNSS
  interference state, NAVTEX in force, nearest Sentinel‑1 pass, indicator
  timeline, explicit contra‑evidence, statement of limits) and export it in
  four shapes: underwriter / IMO / sanctions / prosecutor.

## Design decisions carried from the plan

| Plan point | Where it lives |
|---|---|
| Dark ≠ suspicious; the cooperative source is the **declared manifest**, not AIS | `manifest.py`, `tracks.py` gap classification |
| Every score is a sum of **separable log‑likelihood ratios in decibans**, each pointing back to a raw record, with a home for exculpatory evidence | `ledger.py` |
| Four‑way **gap classification**: receiver‑coverage / slot‑collision / defensive‑silence / unexplained — only the last is an indicator | `tracks.py` |
| **Spoofing vs ambient jamming** discriminator: causal jam/spoof table, neighbourhood binomial LLR, synthetic‑track fingerprints, range‑free bearing‑rate test | `spoofing.py`, `interference.py` |
| Offline identity validation (IMO check digit, MMSI structure/MID) — jamming‑immune | `identity.py` |
| Prioritisation as **deadline scheduling**, feasibility gate, restraint term, explicit **abstain** class | `prioritisation.py` |
| Threat behaviours ranked for this AOI (fast low‑freeboard contact → corridor deviation → drifting object → loiter → STS → gap‑then‑reappear) | `detectors.py` |
| Forensic package + four export shapes, hashed raw evidence, append‑only log | `forensic.py` |
| Retro‑validation with a true‑negative case; metrics = precision@5, alerts/operator‑hour, median lead time, Brier | `retro.py` |
| Real vs simulated disclosed plainly | `scenario.py` docstring, forensic `limits` |

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

maritime-sa demo                 # watch queue + evidence cards for the seeded scenario
maritime-sa demo --cards EO-FAST-01 AIS-273345001
maritime-sa forensic --export underwriter
maritime-sa retro                # retro-validation metrics
maritime-sa serve                # FastAPI on http://127.0.0.1:8000  (/docs)

pytest -q
```

## Seeded scenario (`scenario.py`)

A reproducible 6‑hour window over the Black Sea basin. The scored vignettes
play out on the NW shelf off Odesa; the rest of the basin is there as
context — the Constanta/Bosphorus and Caucasus shipping lanes, ~16 ports
from Izmail to Batumi, coastal EO sites on the Romanian, Turkish and
Georgian shores, and the historical basin‑wide GNSS‑interference
climatology (a persistent elevated band over occupied Crimea and the
eastern basin).

- 6 manifested merchants on the declared Odesa corridor; two go
  **defensively dark** mid‑transit (classified as such, not flagged). 6 more
  run the other basin lanes, routine and left alone.
- A **GNSS‑denial footprint** with ~14 non‑cooperative hulls degrading
  together — exculpated by the neighbourhood test and the ADS‑B‑corroborated
  interference field, and routed to *monitoring*, not the dispatch queue.
- A **lone identity spoofer** wearing a manifested ship's name/IMO from a
  clean cell — caught by jamming‑immune evidence (duplicate identity,
  hull‑size mismatch) plus synthetic‑track fingerprints; the real hull is
  separately marked as the identity‑theft victim.
- A **fast, low‑freeboard night contact** with a wake signature closing on an
  anchored laden merchant — leads the queue on time‑to‑impact, recommends an
  air‑defence cue, not a boat.
- A **shadow‑fleet tanker**: STS outside the anchorage + a gap‑then‑reappear
  consistent with a call at an occupied port — produces a dossier, no
  dispatch.
- A **drifting object** whose velocity matches the local current+wind — a
  hazard broadcast, not a threat alert.
- A past **strike on a bulk carrier** for forensic replay.

## Architecture (this repo = the Python core)

```
AIS feed ─┐
manifest ─┤
NAVTEX   ─┼─▶ TrackEngine ─▶ gap classification
gpsjam   ─┤        │
Sentinel1─┘        ▼
EO/thermal ─▶ EO geometry ─▶ Contact fusion
                              │
              spoofing.assess_gnss (causal table, neighbourhood, fingerprints, bearing-rate)
                              │
                    detectors.run_all ─▶ Indicators (+ ledger terms)
                              │
                    prioritisation.prioritise ─▶ dispatch queue / monitoring / suppressed
                              │
                    forensic.build_forensic_package ─▶ signed JSON ×4 exports
```

The live ingest workers from build plan §5 are out of scope here; `api.py`
is the boundary they would sit against. A Next.js/MapLibre console for this
API lives in [`frontend/`](frontend/) — watch queue, evidence ledger,
per-contact tracks, geofences, the GNSS-denial field, and the forensic
package on one map. Run `maritime-sa serve`, then `cd frontend && npm
install && npm run dev`.

## Status: real vs simulated

**Modelled for real** — AIS ingest & tracks, gap classification, geofences,
the GNSS interference field and spoof/jam discrimination maths, identity and
(stub) sanctions matching, the whole deciban ledger, prioritisation, the
forensic packager, retro‑validation.

**Simulated** — the coastal EO/thermal feed and its geolocation; the declared
manifest (reconstructed shape, not the real caravan plan); the fast‑contact
scenario; the Sentinel‑1 pass metadata.

**Unavailable, stated as such** — satellite AIS, coastal radar, real manifest
access, real air‑defence status.
