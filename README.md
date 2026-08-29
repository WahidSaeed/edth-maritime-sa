# Maritime SA — Black Sea

Reference implementation of the build plan in `maritime-sa-build-plan.md`
(EDTH Hamburg challenge #02, reframed from the Baltic cable case to the
Ukrainian maritime corridor). Pure Python, rule‑based + simple statistics,
no ML. Runs offline against a seeded scenario, or against **live and
archived public data** — see [Data sources](#data-sources).

> The tool **classifies and prioritises**. It does not engage, cue weapons,
> generate firing solutions, or assert intent. Every recommendation names a
> *protective* action (build plan §11).

## What it does

Two modes over one data model:

- **Watch mode** — fuse the declared transit manifest, live navigational
  warnings, an independent GNSS‑interference field, and a degraded/adversarial
  AIS picture into a **ranked queue of contacts of concern**, each with an
  evidence card: track, indicators, an additive‑decibel confidence ledger, and
  the *cheapest sufficient* protective action. Any card exports to a
  one‑file **PDF** — same text, stamped with the scene instant and the
  weights hash — for the escalation that leaves the console.

  > **No EO/thermal in the live picture.** There is no public feed for coastal
  > EO sites on this coast, so EO contacts exist **only in the seeded
  > scenario**. The live path declares the layer unavailable rather than
  > substituting synthetic contacts into a real scene — see
  > [Status: real vs simulated](#status-real-vs-simulated).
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
| Weights are **data, not code**: one reviewable file, its sha256 stamped on every verdict, correlated terms grouped into **families capped before the posterior** | `weights.py`, `evidence_weights.yaml` |
| An accusation must show **what it ruled out** — serialising a one‑sided case raises | `ledger.py` `considered_and_rejected`, `forensic.py` |
| Four‑way **gap classification**: receiver‑coverage / slot‑collision / defensive‑silence / unexplained — only the last is an indicator | `tracks.py` |
| **Spoofing vs ambient jamming** discriminator: causal jam/spoof table, neighbourhood binomial LLR, synthetic‑track fingerprints, range‑free bearing‑rate test | `spoofing.py`, `interference.py` |
| Offline identity validation (IMO check digit, MMSI structure/MID) — jamming‑immune | `identity.py` |
| Prioritisation as **deadline scheduling**, feasibility gate, restraint term, explicit **abstain** class | `prioritisation.py` |
| Threat behaviours ranked for this AOI (fast low‑freeboard contact → corridor deviation → drifting object → loiter → STS → gap‑then‑reappear) | `detectors.py` |
| Forensic package + four export shapes, hashed raw evidence, append‑only log | `forensic.py` |
| Retro‑validation with a true‑negative case; metrics = precision@5, alerts/operator‑hour, median lead time, Brier | `retro.py` |
| Real vs simulated disclosed plainly | `sources/base.py` `Provenance`, `GET /provenance`, forensic `limits` |
| Live + archived ingest for every layer that has a free public source | `sources/`, `scenario.build_live_scene` / `build_archive_scene` |

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

maritime-sa demo                 # watch queue + evidence cards for the seeded scenario
maritime-sa demo --cards EO-FAST-01 AIS-273345001
maritime-sa demo --cards EO-FAST-01 --card-pdf out/   # each card as a PDF too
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

## Data sources

`scenario.py` builds three scenes with the same `Scene` shape:

| builder | window | what it uses |
|---|---|---|
| `build_watch_scene()` | fixed seeded epoch | the synthetic Black Sea scenario — no network, no keys. Still the default, and still the labelled set `retro.py` scores against |
| `build_live_scene()` | ending now | the live connectors below |
| `build_archive_scene(at)` | ending at a past instant | the archive connectors below |

Each connector takes a window and decides for itself whether it is live or
historical:

| Scene layer | Live | Archive | Key |
|---|---|---|---|
| AIS positions | `aisstream.io` WebSocket, bbox‑filtered | local replay store (`sources/ais_store.py`) | free key |
| GNSS interference | `adsb.lol` — per‑aircraft NIC/NACp | `gpsjam.org` daily H3 tiles | **none** |
| Currents + wind | Open‑Meteo Marine + Forecast | Open‑Meteo reanalysis | **none** |
| AIS‑derived events | — | Global Fishing Watch v3 (encounters/STS, gaps, loitering, port visits) | free token |
| Navigational warnings | NGA Maritime Safety Info broadcast (`sources/navtex.py`) — mine danger areas and corridor instructions parsed into geofence zones | cached response | **none** |
| Declared manifest | operator‑supplied JSON (`$MARITIME_MANIFEST`) | same | — |
| Coastal EO/thermal | **none — no public feed exists.** Seeded scenario only; the live path reports the layer unavailable | | |

Three layers need **no credentials**, so a real ambient‑interference field, a
real drift field and real navigational warnings come up out of the box:

```bash
pip install -e ".[live]"

maritime-sa sources                      # what each layer can currently reach
maritime-sa demo --at 2026-03-14T02:00Z  # archived window, 6 h by default
maritime-sa demo --live --listen 2m      # live window

export AISSTREAM_API_KEY=...   # https://aisstream.io       (free)
export GFW_API_TOKEN=...       # globalfishingwatch.org/our-apis (free)
export MARITIME_MANIFEST=./manifest.json
```

### Why the archive works the way it does

No free API serves historical raw Black Sea AIS, and the build plan is
explicit that the system must not depend on commercial satellite AIS. So the
archive is what this system **recorded while it was running**:

```bash
maritime-sa record --for 30m       # append live AIS to the replay store
maritime-sa demo --at <that time>  # replay it, scored end to end
```

`$MARITIME_CACHE_DIR` points at **`data/cache/` inside this repository**
(`.env.example`, `docker-compose.yml`), so the recorded AIS days and the
archived HTTP responses are committed and pushed to origin. That is what
makes the demo reproducible: `maritime-sa demo --at <t>` replays real
recorded tracks with no key, no network and no aisstream dependency. See
`data/cache/README.md`.

For host runs, export it relative to the repo root:

```bash
export MARITIME_CACHE_DIR="$PWD/data/cache"   # or: set -a; . ./.env; set +a
```

### Two things deliberately *not* automated

- **The manifest is never reconstructed from AIS.** Build plan §0 inverts
  the usual design: the cooperative‑track source is the declared transit
  manifest, and AIS is the noisy, partially‑adversarial secondary. Deriving
  one from the other would collapse that inversion. With no manifest file,
  every contact is simply unmanifested — which the pipeline treats as
  *uncorroborated*, not *hostile*.
- **A degraded layer is never backfilled with synthetic data.** A real scene
  with the AIS layer down reports zero contacts and says why. "Absence of
  evidence" is the dangerous failure mode (build plan §10), so a thin real
  picture must never be able to pass for a complete simulated one.

`Provenance` carries this at runtime — per layer: live, archive, or
unavailable and the reason:

```
$ maritime-sa sources --at 2026-08-26T12:00:00Z

data provenance  (archive window, 1787724000..1787745600)
  [FAIL] ais           ais_store    unavailable      0 rec  no recorded coverage for 2026-08-26
  [ok  ] interference  gpsjam       archive      29925 rec  1/1 day(s), 6 H3 cells above 35% bad-aircraft
  [ok  ] environment   open-meteo   archive          2 rec  current 0.22 kn -> 270 deg, wind 12.3 kn -> 231 deg
  [FAIL] manifest      manifest_file unavailable     0 rec  no manifest supplied -- set MARITIME_MANIFEST
  [FAIL] derived_events gfw          unavailable     0 rec  no API key -- set GFW_API_TOKEN
  [FAIL] eo            eo           unavailable      0 rec  no public feed for the coastal EO/thermal sites
  degraded layers: ais, derived_events, eo, manifest
```

The API serves the same thing at `GET /provenance`, and every scene payload
carries a summary of it. Configure the served scene with
`MARITIME_SCENE_SOURCE=synthetic|live|archive` (+ `MARITIME_SCENE_AT`);
`POST /scene/refresh` rebuilds it.

### Scrubbing back through recorded time

The console has a time scrubber along the bottom: drag back through recorded
history, release at the right‑hand end to return to live.

It is built around one measurement — a scene build plus a pipeline run costs
**~0.9 s**, dominated by scoring rather than I/O — so it never asks the server
for a scene per drag step. `GET /tracks` returns one window's tracks with a
`times` array parallel to each polyline's coordinates, and the playhead is a
binary search over that array in the browser. Only *leaving* the loaded window
refetches.

| surface | what it does |
| --- | --- |
| `GET /replay/coverage` | the store's real extent, per recorded day |
| `GET /tracks?at=` | every track in a window, with per‑vertex times |
| `?at=` on scene endpoints | archived window ending at that instant |

Two deliberate constraints:

- **The scrubber's droppable regions are the days actually recorded.** The
  store holds only what the receivers heard, so unrecorded stretches are drawn
  hatched and cannot be dropped on. A smooth continuous bar would imply
  observation that never happened — §10's "absence of evidence" failure
  reintroduced in the UI.
- **Scrubbing moves ships, not verdicts.** The queue, ledger and evidence
  cards are computed when a window is built and are *not* recomputed per
  playhead step. The sidebar dims and the scrubber says `verdicts as at window
  end` rather than letting a stale verdict sit beside a moved ship as though
  the two agreed.

Naming an instant always replays the store, even for a time inside the
six‑hour live horizon — `Window(replay=True)`. Without that override,
scrubbing back an hour would silently re‑open the live stream and label the
present moment with a past timestamp.

## Findings from wiring the real sources

Probed 2026‑08‑29 against the live public endpoints. These are the results
that changed the design, and the limits worth knowing before quoting a
number off this system.

### What is actually reachable

| Source | Key | Verified | Notes |
|---|---|---|---|
| `adsb.lol` | none | ✅ live | 76–93 aircraft over the basin per poll; `nic` + `nac_p` per aircraft. Returns **403 to a bare library User‑Agent** — it needs a real one |
| `gpsjam.org` | none | ✅ archive | one gzipped CSV per UTC day, H3 res‑4, ~48 k rows globally. Needs `h3` to decode cell ids |
| Open‑Meteo | none | ✅ live + archive | Marine API for currents, Forecast/Archive API for wind |
| `aisstream.io` | free | ⚠️ not exercised | no key on hand; normalisers unit‑tested against the documented message shape |
| Global Fishing Watch v3 | free | ⚠️ not exercised | endpoint alive, returns 401 without a token |
| OpenSky | none | ❌ rejected | returned `states: null` for every Black Sea bbox tried; anonymous access is too rate‑limited to rely on. `adsb.lol` used instead |

**No free API serves historical raw AIS for the Black Sea.** Commercial
satellite AIS (Spire/Kpler/Windward) does, and build plan §2 says not to
build around it. That single fact is why the archive is a replay store of
what this system recorded, rather than a query against somebody's history.

### The ADS‑B layer is blind exactly where the vignettes are

The strongest contribution to I(x, t) — the one the tech doc calls "evidence
they can't forge", because an adversary spoofing one hull's AIS cannot make
overflying aircraft degrade — **has no coverage over the north‑west shelf**.
Ukrainian airspace is closed, so nothing overflies the Odesa approaches to
report NIC.

Sampling the field at four points, live and from the daily archive:

| | live snapshot | daily archive |
|---|---|---|
| NW shelf (Odesa) | *no data* — `unknown` | *no data* — `unknown` |
| Crimea | 0.578, var 0.273 → `unknown` | **0.204**, var 0.064 |
| Bosphorus | 0.022, var 0.160 → `unknown` | **0.056**, var 0.060 |
| Batumi | 0.179, var 0.166 → `unknown` | **0.005**, var 0.060 |

Two things follow, and both are load‑bearing:

- **Over the corridor itself, the field falls back to the climatological
  prior and reports `unknown: True`.** It does *not* report a clean sea.
  That is the correct behaviour — the tech doc is explicit that "we don't
  know the interference state here" is a different report line from "there
  was none" — but it means the exculpatory half of the spoof‑vs‑jam
  discriminator runs on the weaker AIS‑derived contributions in the one
  place it matters most. State this before a judge asks.
- **A single live poll is too sparse to constrain the estimate.** Every live
  sample above came back `unknown` on variance alone; the daily archive,
  with far more aircraft‑hours per cell, is confident. Live mode needs ADS‑B
  accumulated across many polls before the field is usable. One snapshot is
  honest but uninformative.

The archived climatology does independently confirm what the seeded scenario
hard‑codes: elevated interference over occupied Crimea and the eastern
basin, low in the west.

### Three normalisation traps

Each of these silently breaks a detector rather than raising anything, so
each is converted in exactly one place and unit‑tested:

- **The AIS UTC‑second field is not a timestamp.** Values 60–63 are the
  EPFS confessing GNSS trouble — the whole exculpatory path in the causal
  table. Most AIS wrappers discard it as redundant with the reception time.
  `sources/aisstream.py` maps it through explicitly, alongside the
  position‑accuracy and RAIM bits.
- **Open‑Meteo mixes two direction conventions.** `ocean_current_direction`
  is oceanographic (the way the water moves *towards*);
  `wind_direction_10m` is meteorological (the way the wind blows *from*).
  Using them as-is puts predicted drift in the opposite quadrant, turning a
  hazard broadcast into a missed threat.
- **AIS "no data" sentinels are in‑band.** SOG 102.3, COG 360, heading 511,
  ROT ±128 all mean *absent*, and reach the kinematics as real values if
  passed straight through.

### Two ways the ledger was overconfident

Both were found by moving every dB constant into `evidence_weights.yaml` and
asking which of them are actually independent draws. Summing log‑likelihood
ratios assumes conditional independence; these two groups plainly are not, and
each correlated group is now clamped to a family cap *before* it enters the
posterior.

- **Three readings of one regional denial.** The ambient interference field
  (−7 dB), the neighbourhood agreeing that peers are degrading together (up to
  −20 dB) and the transponder confessing EPFS trouble (−5 dB) are three views
  of the same jamming. Summed uncapped they put the seeded jamming cluster at
  **−44.8 dB**; capped at −14 they sit at −26.8 dB. Still exculpated, still
  routed to monitoring at P=0.00 — but the exculpatory direction is the
  dangerous one, because that is the arithmetic that talks you out of a real
  spoofer sitting inside a jammed cell.
- **One silence charged twice.** The gap classifier's `unexplained` term and
  the gap‑then‑reappear detector were both scoring the same stretch of
  silence: the shadow‑fleet tanker went from **+15.2 to +12.2 dB**.

Every clamp is rendered — as its own row in the evidence card and the ledger
table, with the reason. A discount that shrinks silently between the term list
and the total is what destroys a witness.

### The synthetic‑motion tests fire on ordinary harbour traffic

Calibrated against real Marine Cadastre AIS, not tuned. The three
synthetic‑track fingerprints (jitter autocorrelation, LSB grid‑quantisation,
too‑perfect kinematics) only mean anything for a vessel that is **underway**
(SOG ≥ 2 kn *and* moved ≥ 300 m) and observed on a **high‑rate feed** (≤ 20 s
between fixes):

- a moored ship legitimately has near‑zero jitter — it is not moving, so the
  residuals are receiver noise about a fixed point;
- a decimated feed makes a clean straight autopilot leg look "too regular",
  because reported and differenced SOG/COG agree to the rounding once you
  sample them a minute apart.

Without the guards roughly **a third of normal harbour traffic** reads as
spoofed. A guard that trips reports *not applicable* and writes a line into
`limits` — never *clean*. An untestable hull is not an exonerated one.

The guards then have to not swallow the one case they look like: a hull
**reporting 12 kn from a position that has not moved**. That is not an
untestable track, it is a contradiction, and it is now scored directly as
`REPORTED_MOTION_FROZEN` before the guards run. Two constraints keep it off
ordinary traffic — the *reported* speed must itself be underway (a vessel
swinging at anchor reports a few tenths of a knot, which integrates to
hundreds of metres it never meant to travel), and the window must be
contiguous (measuring across a 50‑hour AIS gap measures the gap, which the gap
classifier already scores). Both of those were false positives caught on the
seeded scenario before this shipped.

It is a jamming‑*caused* class, so the causal table lets the ambient field and
the neighbourhood exculpate it — which is the whole discriminator in one
result: the same frozen position is a spoofer when it is alone and a jamming
victim when 13 of its 18 neighbours show it too.

### One methodology bug caught in review

gpsjam is *derived from* ADS-B integrity. Feeding a day's tile into both the
`adsb` and the `prior` contributions of `InterferenceField` — tempting, since
it is also a fair climatology for that day — double‑counts one observation
across two terms the estimator treats as independent, narrowing the variance
on the strength of a single measurement. It now writes the ADS‑B
contribution only.

Two resolution mismatches are handled the same honest way, by widening
variance rather than inventing detail: gpsjam is **daily** against the
field's 15‑minute steps, and H3 res‑4 (~1770 km²) is about **3× coarser**
than a 0.25° cell at 45 °N (~550 km²).

### What the end‑to‑end replay showed

Recording a feed, replaying the window, and scoring it produces the same
verdicts as the in‑memory scenario — the spoofer ranks #1 at +11.9 dB off
re‑ingested data. But the archive run surfaced something the seeded demo
hides:

```
 1  AIS-271000999     0.94  +11.9  generate_dossier   gnss_spoofing_suspected
 2  AIS-271000445     0.68   +3.2  generate_dossier   gnss_spoofing_suspected
```

With no manifest loaded, **both halves of the stolen‑identity pair get
flagged** — the impostor and the real MV ANATOLIA. Both carry the same
ledger term, *"declared identity broadcast by a second MMSI 92 nm away"*.
That is jamming‑immune evidence that **one of these two is lying**, and
nothing in the AIS picture says which one: the whole point of stealing an
identity is that the theft is symmetric from the outside. The declared
manifest is what breaks the tie.

So build plan §0's inversion shows up here as a measurable result rather
than an argument — and it is the concrete reason the manifest is never
reconstructed from AIS. A manifest derived from the same AIS stream would
have contained the impostor too, and would have exonerated it.

## Architecture (this repo = the Python core)

```
aisstream / ais_store ─┐
manifest file         ─┤
NAVTEX                ─┼─▶ TrackEngine ─▶ gap classification
adsb.lol / gpsjam     ─┤        │
Sentinel1             ─┘        ▼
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

The connectors in `sources/` are the ingest side of build plan §5, in-process
rather than as separate workers; `api.py` is the boundary a worker fleet
would sit against instead. A Next.js/MapLibre console for this
API lives in [`frontend/`](frontend/) — watch queue, evidence ledger,
per-contact tracks, geofences, the GNSS-denial field, and the forensic
package on one map. Run `maritime-sa serve`, then `cd frontend && npm
install && npm run dev`.

## Status: real vs simulated

**Live or archived real data** — AIS positions (`aisstream.io`, or replayed
from the local store), the ADS‑B half of the GNSS interference field
(`adsb.lol` live, `gpsjam.org` archived), currents and wind (Open‑Meteo),
**navigational warnings (NGA Maritime Safety Information — mine danger areas
and Ukrainian coastal‑approach instructions, parsed into live geofence
zones)**, and AIS‑derived encounter/gap/loitering/port‑visit events (Global
Fishing Watch).
The AIS self‑report and behavioural halves of the interference field are
computed off the real feed.

**Modelled for real** — AIS ingest & tracks, gap classification, geofences,
the GNSS interference field and spoof/jam discrimination maths, identity and
(stub) sanctions matching, the whole deciban ledger, prioritisation, the
forensic packager, retro‑validation.

**Simulated, seeded scenario only** — the coastal EO/thermal feed and its
geolocation; the seeded scenario's manifest, vessel metadata and fast‑contact
case; the Sentinel‑1 pass metadata. In live and archived mode these layers are
reported unavailable rather than faked — `GET /provenance` says which.

There is **no EO in a live scene**: no public feed exists for coastal EO sites
on this coast, so `EO-FAST-01` and `EO-DRIFT-01` appear under
`MARITIME_SCENE_SOURCE=synthetic` and nowhere else. SAR is likewise
metadata‑only — `Sentinel1Pass` is a forensic field with no connector behind
it. Neither is claimed as a working fusion input.

**Unavailable, stated as such** — satellite AIS, coastal radar, real manifest
access, real air‑defence status, and — measured, not assumed — **ADS‑B
coverage over the Odesa approaches**, because the airspace is closed. The
interference field reports `unknown` there rather than clean; see
[Findings](#the-adsb-layer-is-blind-exactly-where-the-vignettes-are).
