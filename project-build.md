# TRUSTLINE — Maritime Track Integrity Engine

**Build specification for Claude Code.**
Project codename: `trustline`. AOI: Greater Odesa approaches, Black Sea.
Challenge: EDTH Hamburg #02 — Guarding the Maritime Approaches.

---

## 0. Read this before writing any code

### 0.1 What this system does

TRUSTLINE answers one question about every vessel in the AOI:

> **Can I trust what this ship is telling me about itself — and if not, is that the environment's fault or the ship's?**

It is not a threat-detection system. It is not a targeting system. It is a **track integrity layer** that sits underneath any maritime picture and marks each track as trustworthy, environmentally degraded, or adversarially manipulated — with a decomposable evidence record for each verdict.

### 0.2 The two false assumptions this system exists to kill

Every commercial maritime AI platform (Windward, Spire, Kpler, Pole Star) assumes:

1. `AIS off` ⟹ suspicious
2. `position implausible` ⟹ vessel is lying

Both are **false in the Black Sea**. Merchant masters kill AIS to avoid being targeted, and regional GNSS denial corrupts positions for hundreds of vessels simultaneously. A system built on those assumptions produces an alert queue with a false-positive rate high enough that operators stop reading it.

**Design consequence, and this governs every module:** the default verdict is `TRUSTED`. The system's primary job is to *exonerate*. An indicator only fires when every benign explanation has been tested and rejected, and the rejected explanations must appear in the output.

### 0.3 Non-negotiable engineering principles

| # | Principle | Enforcement |
|---|---|---|
| P1 | **No ML in any decision path.** Perception may be learned; judgment may not. | Any function that returns a verdict, score, or flag must be deterministic and unit-testable with fixed inputs. No model inference inside `fusion/`. |
| P2 | **Every verdict is decomposable.** | Verdicts are a sum of named, individually-sourced evidence terms. No opaque scalars. |
| P3 | **Exculpatory evidence is first-class.** | Negative-LLR terms are stored, surfaced, and rendered with equal prominence to positive ones. A verdict with no considered-and-rejected hypotheses is a bug. |
| P4 | **Blind ≠ clear.** | Every verdict carries an explicit observability state. Absence of evidence must never render as absence of threat. |
| P5 | **Replayable.** | Every verdict must be reproducible from stored raw records + config hash. No wall-clock dependencies in scoring. |
| P6 | **Degrades offline.** | The full stack must run with the network cable pulled, from recorded data. |

If a proposed implementation violates P1–P6, do not implement it. Raise it instead.

### 0.4 Explicit non-goals — do not build these

- Fire control, weapon cueing, engagement recommendation, or any interface to a system that does those things.
- Intent assertion. The system reports *observation*, *inference*, and *hypothesis* as separate, labelled categories. It never states what a vessel *intends*.
- Autonomous action of any kind. Output is advisory to a human watch officer.
- Identification of individuals, crew, or ownership beyond what open sanctions data already publishes.

### 0.5 Honest framing on "production military grade"

A 48-hour build is not fielded military software, and the deck must not claim it is. What this spec targets is **production-*grade engineering practice*** — typed interfaces, deterministic scoring, full audit trail, offline operation, real test coverage on the core discriminator — in a demonstrable prototype. §14 lists what actual fielding would additionally require. Include that slide. Overclaiming in this domain is a safety problem, not just a credibility one.

---

## 1. Scope

### 1.1 In scope (build these)

1. AIS ingest → normalized message store → per-vessel track reconstruction
2. **Synthetic transit manifest** — the cooperative-track source that makes `DEFENSIVE_SILENCE` evidence rather than inference
3. **Gap classifier** — every AIS silence attributed to a cause
4. **GNSS environment layer** — regional interference state as a queryable raster
5. **Jam-vs-spoof discriminator** — the core IP (§6)
6. **Camera bearing-rate cross-check** — independent physical verification (§7). This is the EO half of the challenge's "fuse EO + AIS"; it is not optional.
7. **Evidence ledger** — log-likelihood accumulation in decibans (§8)
8. **Evidence card API + UI** — the verdict, its terms, and its raw provenance
9. **Replay scrubber** — a timeline control over the golden window, so a judge can watch verdicts change rather than take them on trust
10. **Retro-validation harness** — replay historical windows, score system output (§11)

### 1.2 Out of scope for this build

Threat taxonomy beyond track integrity, scarce-asset prioritisation, forensic export formats, sanctions dossier generation, SAR cross-cue automation, convoy sequencing, real manifest integration (the synthetic table is in scope; wiring to an actual USPA feed is not).

Some of these are stubbed at the interface level (see §9.5) so the architecture doesn't have to be rewritten to add them. Do not implement them.

---

## 2. Stack

```
Language        Python 3.12 (backend), TypeScript 5.x (frontend)
API             FastAPI + Pydantic v2, SSE for live push
DB              PostgreSQL 16 + PostGIS 3.4 + TimescaleDB (optional, for ais_message hypertable)
Cache/bus       Redis 7 (pub/sub + hot track state)
Geo             shapely 2.x, pyproj, geopandas, h3-py
AIS decode      pyais
Vision          ultralytics (YOLO11n), OpenCV — perception only, see P1
Frontend        Next.js 15 (App Router), MapLibre GL JS, deck.gl, TanStack Query, Tailwind, shadcn/ui
LLM (bounded)   Featherless API — NAVTEX parsing + explanation rendering ONLY (see §10)
Container       Docker Compose, single-host profile
Test            pytest + pytest-asyncio, vitest for frontend, hypothesis for property tests on scoring
```

**Hard dependency rule:** the backend must start and serve a full replay demo with `NETWORK_MODE=offline` and no outbound connectivity. All external calls go through `adapters/` with a recorded-fixture fallback.

---

## 2.5 Data sources

Every source below is wrapped in an adapter under `adapters/` implementing the same Protocol:

```python
class Source(Protocol):
    async def fetch(self, **params) -> RawPayload: ...
    async def replay(self, window_id: str, **params) -> RawPayload: ...
    # fetch() writes a fixture on every call when RECORD_MODE=1.
    # replay() is what runs when NETWORK_MODE=offline. Both must exist. (P6)
```

**Rule: no module outside `adapters/` may make an outbound network call.** Add a test that asserts it.

Verify endpoints and auth flows before committing to them — several of these have changed shape in the last year, and my details may be stale.

### 2.5.1 Vessel position and identity

| Source | Access | Use | Notes |
|---|---|---|---|
| **aisstream.io** | Free API key, WebSocket `wss://stream.aisstream.io/v0/stream` | **Primary live AIS.** Subscribe with a bounding-box JSON message on connect; filter message types 1,2,3,5,18,19,24. | Terrestrial receivers only. Black Sea coverage is patchy — that is data about coverage, not a bug. Feeds the §5.3 coverage model. |
| **Global Fishing Watch API** | Free token, register at gfw | Pre-computed **gap, loitering, encounter (STS), port-visit events** for cross-validation of your own gap classifier. | Huge time-saver. Use it as an *independent check* on your gap output, not as an input — otherwise you can't claim your classifier works. |
| **AIS historical (algorithm dev)** | Danish DMA open AIS; NOAA Marine Cadastre | Unit-test and calibrate the track engine on dense, clean, high-volume data. | Wrong sea, right format. Never demo from it. Never let it into a validation claim. |
| **Satellite AIS** (Spire / Kpler / Windward) | Commercial; ask for a hackathon key | Optional enrichment. | Do not architect around it. If a key arrives, wire it as an extra `Source`; if not, nothing breaks. |

### 2.5.2 GNSS interference — the layer the whole discriminator depends on

| Source | Access | Use |
|---|---|---|
| **gpsjam.org** | Free static daily files; h3-indexed aggregates derived from ADS-B | **Primary interference layer.** Crucially *independent of maritime data* — it cannot be contaminated by the AIS anomalies you're trying to explain. That independence is what makes it evidence rather than circular reasoning. |
| **AIS-derived interference** | Computed in-house from your own ingest | Secondary layer (`source='derived_ais'`, §6.1). Higher spatial/temporal resolution, but **not independent** — weight it lower and never let it alone drive an `ENV_DEGRADED` verdict. |
| Published Black Sea interference studies | Open literature (e.g. C4ADS, Skytruth-type reporting) | Sanity-check your thresholds against known interference geography. Cite one in the deck. |

Fetch gpsjam daily files for your golden window **on day one and commit them**. They are small, and the demo cannot run without them.

### 2.5.3 Environment, geography, hazards

| Source | Access | Use |
|---|---|---|
| **OSM land polygons** (osmdata.openstreetmap.de) or **Natural Earth 10m** | Free download | Land mask for PIS sub-score B. Load into PostGIS, index, buffer 150 m for berth tolerance. |
| **Open-Meteo Marine API** | Free, no key | Wind/current for drift discrimination. Low priority in this scope; wire the adapter, use later. |
| **Copernicus Marine Service** | Free registration | Higher-quality currents. Optional. |
| **NAVTEX / navigational warnings** | Turkish Coastal Safety (Kıyı Emniyeti), Romanian and Bulgarian broadcasts, NAVAREA III, US NGA broadcast warnings | Mine danger areas, restricted zones, corridor changes → geofences. **This is the L1 LLM parsing target (§10).** Free, unstructured, underused. |
| **Ukrainian Navy corridor declarations** | Public announcements, USPA releases | Corridor geometry for the map and for `DEFENSIVE_SILENCE` (T4) geographic test. |
| **EMODnet Human Activities**, **OpenSeaMap** | Free | Ports, anchorages, offshore structures. Black Sea coverage is thinner than North Sea — verify each layer before depending on it. |

### 2.5.4 Identity and reference data

| Source | Access | Use |
|---|---|---|
| **ITU MID table** | Public, static | Ship it as a committed JSON file. `identity.py` must run with zero I/O (§6.5). |
| **AIS ship-type code table** | Static (ITU-R M.1371) | Same — commit it. Needed for T4 and for max-speed priors in PIS sub-score A. |
| **OpenSanctions** | Free API + bulk downloads; vessel entities carry MMSI/IMO | Prior-risk term only. **Out of scope for verdicts in this build** — a sanctions hit says nothing about whether a track is fabricated. Wire the adapter, surface it as context on the card, keep it out of the ledger. |
| **NACP "War & Sanctions" portal** (sanctions.nazk.gov.ua) | Free, has a vessels section | Ukraine-specific designations. Same treatment as above: context, not evidence. |

Resist the temptation to let sanctions status raise a track-integrity score. Conflating "this hull is sanctioned" with "this position is fabricated" is exactly the category error that makes competitor tools untrustworthy.

### 2.5.5 Vision — detector training and validation

| Source | Use |
|---|---|
| **Singapore Maritime Dataset** | Onshore/onboard visible-range vessel detection. Closest match to a fixed coastal camera. |
| **SeaShips** | Large labelled vessel set for detector validation. |
| **MaSTr1325 / MODD** | Small, low-freeboard objects near the horizon — the hard case. |
| **SeaDronesSee** | Small-object maritime detection. |
| **xView3** | SAR dark-vessel detection reference, if SAR gets built (out of scope here). |

Use a **pretrained YOLO11n**, validate on the above, do not train from scratch. The detector is perception only (P1) — its output is a bounding box, never a judgment.

### 2.5.6 Synthetic and recorded data — what the demo actually runs on

| Artifact | How produced | Committed? |
|---|---|---|
| **Golden AIS window** | `replay/recorder.py` against aisstream, ≥6 h, AOI-bounded | **Yes — commit it.** Phase 2 is not done until this exists. |
| **gpsjam slice** for that window | Adapter fetch, cached | Yes |
| **Synthetic camera series** | `vision/` synthetic generator: place a virtual camera, take a real AIS track, render ground-truth bearings, add calibrated noise | Yes (generator + seed, not the frames) |
| **Injected spoof cases** | `tests/synth/` injector, one per C1–C6 signature, applied to a real recorded track | Yes (as seeds + parameters) |
| **Labelled incident set** | `validation/incidents.yaml`, hand-built from open reporting | Yes |

The demo must run entirely from these with the network unplugged. Live feeds are a bonus during the pitch, never a dependency — feeds die on stage.

### 2.5.7 Licensing and attribution

Track the licence of every source in `config/sources.yaml` and render attributions on `/about/provenance`. Copernicus, EMODnet, OSM, and Natural Earth all carry attribution requirements. GFW and OpenSanctions have terms worth reading before you put their data in a deck. This is five minutes of work and it is the difference between a prototype and something a buyer's legal team can look at.

---

## 3. Repository layout

```
trustline/
├── docker-compose.yml
├── docker-compose.offline.yml
├── .env.example
├── config/
│   ├── aoi.yaml                 # AOI polygon, corridor geometry, camera sites
│   ├── evidence_weights.yaml    # ALL LLR values. Versioned. Hashed into every verdict.
│   └── thresholds.yaml          # every numeric threshold, no magic numbers in code
├── backend/
│   ├── trustline/
│   │   ├── adapters/            # external I/O, each with record/replay mode
│   │   │   ├── aisstream.py
│   │   │   ├── gfw.py
│   │   │   ├── gpsjam.py
│   │   │   ├── navtex.py
│   │   │   ├── copernicus.py    # stub for this build
│   │   │   └── featherless.py
│   │   ├── ingest/
│   │   │   ├── normalize.py     # raw AIS -> AisMessage
│   │   │   └── writer.py        # batched inserts
│   │   ├── tracks/
│   │   │   ├── builder.py       # messages -> Track
│   │   │   ├── kinematics.py    # SOG/COG/ROT derivation, achievability
│   │   │   └── gaps.py          # GAP CLASSIFIER (§5)
│   │   ├── environment/
│   │   │   ├── interference.py  # GNSS layer (§6.1)
│   │   │   ├── coverage.py      # receiver coverage model (§5.2)
│   │   │   └── density.py       # local vessel density / slot pressure
│   │   ├── integrity/
│   │   │   ├── implausibility.py # PIS computation (§6.2)
│   │   │   ├── character.py      # noisy-vs-synthetic classifier (§6.3)
│   │   │   ├── neighborhood.py   # correlation test (§6.4)
│   │   │   ├── identity.py       # MMSI/IMO structural validation (§6.5)
│   │   │   └── discriminator.py  # ORCHESTRATOR (§6.6)
│   │   ├── vision/
│   │   │   ├── detect.py         # YOLO wrapper, perception only
│   │   │   ├── geometry.py       # pixel -> bearing (§7.1)
│   │   │   ├── association.py    # bearing gate (§7.2)
│   │   │   └── bearing_rate.py   # THE CROSS-CHECK (§7.3)
│   │   ├── evidence/
│   │   │   ├── ledger.py         # LLR accumulation (§8)
│   │   │   ├── terms.py          # EvidenceTerm registry
│   │   │   └── card.py           # verdict assembly
│   │   ├── api/
│   │   │   ├── routes/
│   │   │   └── sse.py
│   │   ├── replay/
│   │   │   ├── recorder.py       # golden window capture
│   │   │   └── player.py         # deterministic replay clock
│   │   └── validation/
│   │       ├── incidents.yaml    # labelled historical cases
│   │       └── harness.py        # §11
│   └── tests/
├── frontend/
│   └── src/app/...
└── data/
    ├── golden/                   # recorded AIS windows — COMMIT THESE
    └── fixtures/
```

---

## 4. Data model

### 4.1 Core DDL

```sql
CREATE EXTENSION IF NOT EXISTS postgis;

-- Raw, immutable, append-only. Never updated. Source of truth for replay.
CREATE TABLE ais_message (
    id              BIGSERIAL PRIMARY KEY,
    received_at     TIMESTAMPTZ NOT NULL,      -- when WE got it
    reported_at     TIMESTAMPTZ,               -- vessel's own timestamp, may be null/garbage
    mmsi            INTEGER NOT NULL,
    msg_type        SMALLINT NOT NULL,
    position        GEOGRAPHY(POINT, 4326),    -- null for static messages
    sog_kn          REAL,
    cog_deg         REAL,
    heading_deg     SMALLINT,
    rot             REAL,
    nav_status      SMALLINT,
    position_accuracy BOOLEAN,                 -- AIS PA flag; DGPS vs GPS
    raw             JSONB NOT NULL,            -- full decoded payload
    source          TEXT NOT NULL,             -- 'aisstream' | 'replay:<window_id>'
    ingest_batch    UUID NOT NULL
);
CREATE INDEX ON ais_message (mmsi, received_at DESC);
CREATE INDEX ON ais_message USING GIST (position);
CREATE INDEX ON ais_message (received_at DESC);

-- Static/voyage data, latest-wins but history retained (identity churn is an indicator)
CREATE TABLE vessel_static (
    id              BIGSERIAL PRIMARY KEY,
    mmsi            INTEGER NOT NULL,
    observed_at     TIMESTAMPTZ NOT NULL,
    imo             INTEGER,
    call_sign       TEXT,
    name            TEXT,
    ship_type       SMALLINT,
    dim_bow         SMALLINT, dim_stern SMALLINT,
    dim_port        SMALLINT, dim_starboard SMALLINT,
    destination     TEXT,
    eta             TEXT
);
CREATE INDEX ON vessel_static (mmsi, observed_at DESC);

-- Reconstructed tracks. Derived, rebuildable from ais_message.
CREATE TABLE track (
    id              UUID PRIMARY KEY,
    mmsi            INTEGER NOT NULL,
    started_at      TIMESTAMPTZ NOT NULL,
    ended_at        TIMESTAMPTZ NOT NULL,
    geom            GEOGRAPHY(LINESTRING, 4326),
    point_count     INTEGER NOT NULL,
    is_open         BOOLEAN NOT NULL DEFAULT TRUE,
    build_config_hash TEXT NOT NULL
);
CREATE INDEX ON track (mmsi, started_at DESC);
CREATE INDEX ON track USING GIST (geom);

-- Every silence, with an attributed cause.
CREATE TABLE ais_gap (
    id              UUID PRIMARY KEY,
    mmsi            INTEGER NOT NULL,
    gap_start       TIMESTAMPTZ NOT NULL,
    gap_end         TIMESTAMPTZ,               -- null = still silent
    duration_s      INTEGER,
    last_position   GEOGRAPHY(POINT, 4326),
    reappear_position GEOGRAPHY(POINT, 4326),
    implied_speed_kn REAL,                     -- distance/duration, sanity check
    classification  TEXT NOT NULL,             -- see GapClass enum
    confidence      REAL NOT NULL,
    rationale       JSONB NOT NULL,            -- which tests fired, with values
    CHECK (classification IN (
        'COVERAGE','SLOT_COLLISION','DEFENSIVE_SILENCE',
        'STATIONARY_MOORED','TRANSMITTER_FAULT','UNEXPLAINED'
    ))
);
CREATE INDEX ON ais_gap (mmsi, gap_start DESC);
CREATE INDEX ON ais_gap (classification);

-- Declared transit manifest. The cooperative-track source.
-- SYNTHETIC for this build: reconstructed from published USPA arrival/
-- departure notices, NOT the real caravan plan. Never present it as real.
CREATE TABLE transit_manifest (
    id              UUID PRIMARY KEY,
    mmsi            INTEGER NOT NULL,
    vessel_name     TEXT,
    declared_from   TIMESTAMPTZ NOT NULL,
    declared_until  TIMESTAMPTZ NOT NULL,
    corridor_id     TEXT NOT NULL,
    direction       TEXT NOT NULL,             -- 'INBOUND' | 'OUTBOUND'
    port            TEXT,
    provenance      TEXT NOT NULL,             -- 'synthetic:uspa_public' | 'operator_entry'
    CHECK (declared_until > declared_from)
);
CREATE INDEX ON transit_manifest (mmsi, declared_from DESC);

-- The verdict. One current row per vessel; history retained.
CREATE TABLE integrity_verdict (
    id              UUID PRIMARY KEY,
    mmsi            INTEGER NOT NULL,
    computed_at     TIMESTAMPTZ NOT NULL,
    verdict         TEXT NOT NULL,             -- see Verdict enum
    posterior_db    REAL NOT NULL,             -- decibans
    posterior_p     REAL NOT NULL,
    observability   TEXT NOT NULL,             -- FULL | DEGRADED | BLIND
    terms           JSONB NOT NULL,            -- EvidenceTerm[]
    weights_hash    TEXT NOT NULL,             -- hash of evidence_weights.yaml
    code_version    TEXT NOT NULL,
    inputs_digest   TEXT NOT NULL,             -- hash of the record ids consumed
    CHECK (verdict IN (
        'TRUSTED','ENV_DEGRADED','IDENTITY_ANOMALY',
        'POSITION_FABRICATED','ABSTAIN'
    ))
);
CREATE INDEX ON integrity_verdict (mmsi, computed_at DESC);
CREATE INDEX ON integrity_verdict (verdict, computed_at DESC);

-- GNSS interference, gridded. h3 res 5 (~250km² cells) is enough.
CREATE TABLE interference_cell (
    h3_index        TEXT NOT NULL,
    window_start    TIMESTAMPTZ NOT NULL,
    window_end      TIMESTAMPTZ NOT NULL,
    index_value     REAL NOT NULL,             -- 0..1 normalized
    source          TEXT NOT NULL,             -- 'gpsjam' | 'derived_ais'
    sample_count    INTEGER,
    PRIMARY KEY (h3_index, window_start, source)
);

-- Receiver coverage prior, learned from historical message density.
CREATE TABLE coverage_cell (
    h3_index        TEXT PRIMARY KEY,          -- res 7
    msg_per_vessel_hour REAL NOT NULL,
    p_reception     REAL NOT NULL,             -- 0..1
    sample_hours    REAL NOT NULL,
    computed_at     TIMESTAMPTZ NOT NULL
);

-- Camera detections. Perception output only.
CREATE TABLE visual_detection (
    id              UUID PRIMARY KEY,
    camera_id       TEXT NOT NULL,
    frame_at        TIMESTAMPTZ NOT NULL,
    bbox            JSONB NOT NULL,            -- {x,y,w,h} px
    bearing_deg     REAL NOT NULL,             -- true bearing from camera
    bearing_sigma   REAL NOT NULL,
    detector_conf   REAL NOT NULL,
    visibility      REAL NOT NULL,             -- per-frame, 0..1, see §7.5
    frame_ref       TEXT                       -- path/hash of stored frame
);
CREATE INDEX ON visual_detection (camera_id, frame_at DESC);

-- Visual track (a sequence of detections believed to be one object)
CREATE TABLE visual_track (
    id              UUID PRIMARY KEY,
    camera_id       TEXT NOT NULL,
    started_at      TIMESTAMPTZ NOT NULL,
    ended_at        TIMESTAMPTZ NOT NULL,
    detection_ids   UUID[] NOT NULL,
    associated_mmsi INTEGER,                   -- null = unassociated contact
    association_conf REAL
);

-- Immutable audit log. Append-only, no UPDATE/DELETE grant.
CREATE TABLE audit_log (
    id              BIGSERIAL PRIMARY KEY,
    at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor           TEXT NOT NULL,             -- 'system' | operator id
    action          TEXT NOT NULL,
    subject_mmsi    INTEGER,
    detail          JSONB NOT NULL,
    prev_hash       TEXT NOT NULL,
    hash            TEXT NOT NULL              -- H(prev_hash || row content)
);
```

### 4.2 Enums (Python, mirror in TS)

```python
class GapClass(StrEnum):
    COVERAGE            = "COVERAGE"            # exculpatory
    SLOT_COLLISION      = "SLOT_COLLISION"      # exculpatory
    DEFENSIVE_SILENCE   = "DEFENSIVE_SILENCE"   # exculpatory (Black Sea specific)
    STATIONARY_MOORED   = "STATIONARY_MOORED"   # exculpatory
    TRANSMITTER_FAULT   = "TRANSMITTER_FAULT"   # weakly exculpatory
    UNEXPLAINED         = "UNEXPLAINED"         # the only indicator

class Verdict(StrEnum):
    TRUSTED             = "TRUSTED"
    ENV_DEGRADED        = "ENV_DEGRADED"        # position untrustworthy, NOT the vessel's fault
    IDENTITY_ANOMALY    = "IDENTITY_ANOMALY"    # who it claims to be is wrong
    POSITION_FABRICATED = "POSITION_FABRICATED" # what it claims to be doing is wrong
    ABSTAIN             = "ABSTAIN"             # insufficient observability — MUST be reachable

class Observability(StrEnum):
    FULL = "FULL"; DEGRADED = "DEGRADED"; BLIND = "BLIND"
```

`ABSTAIN` must fire in the demo. If the system can never say "I don't know", it is lying.

---

## 5. Module: Gap classifier

`tracks/gaps.py`

### 5.1 Gap detection

A gap opens when no position report for MMSI *m* is received for longer than `expected_interval(m) × k`, where `expected_interval` derives from AIS class and nav status (Class A underway ≈ 2–10 s, at anchor ≈ 3 min; Class B ≈ 30 s). Use `thresholds.yaml: gap.k_multiplier` (default 6) and `gap.min_duration_s` (default 900 — below 15 min, do not open a gap; you'll drown in noise).

### 5.2 Classification tests, run in order — first match wins

```
def classify(gap) -> (GapClass, confidence, rationale):

  T1 COVERAGE
     p_recv = coverage_cell.p_reception at gap.last_position
     n_other = count of OTHER vessels whose messages also ceased in the same
               h3 cell within ±10 min of gap.gap_start
     if p_recv < thresholds.coverage.poor_p (0.35): -> COVERAGE, conf 0.9
     if n_other >= thresholds.coverage.co_silence_n (3): -> COVERAGE, conf 0.85

  T2 SLOT_COLLISION
     rho = vessels within 10 nm of gap.last_position at gap_start
     if rho > thresholds.slot.density_n (40) and gap.duration_s < 1800:
        -> SLOT_COLLISION, conf 0.7

  T3 STATIONARY_MOORED
     if last nav_status in {1 at anchor, 5 moored} and
        haversine(last_position, reappear_position) < 200 m:
        -> STATIONARY_MOORED, conf 0.95

  T4 DEFENSIVE_SILENCE
     Black-Sea-specific, and the class that makes the system usable here.
     Two strengths depending on whether the vessel is manifested.

     T4a MANIFESTED (strong, conf 0.85)
       - an active transit_manifest row covers this MMSI at gap_start, AND
       - gap starts within the declared corridor buffer, AND
       - implied_speed_kn over the gap <= plausible service speed
     -> DEFENSIVE_SILENCE, conf 0.85
     A manifested ship going quiet inside its own declared corridor is
     the single most common event in this sea. It is not an indicator.

     T4b INFERRED (weak, conf 0.55) — fallback when no manifest row exists
       - ship_type in cargo/tanker ranges (70-89), AND
       - gap starts within corridor buffer OR approach_polygon, AND
       - implied_speed_kn <= plausible service speed, AND
       - identity is structurally valid (§6.5 passes)
     -> DEFENSIVE_SILENCE, conf 0.55

     Exculpatory in both cases, but it lowers rather than zeroes the LLR.
     Weight T4a and T4b as separate ledger terms (§8) — do not collapse
     them, because the difference between "declared" and "looks normal"
     is exactly the kind of distinction the evidence card exists to show.

  T5 TRANSMITTER_FAULT
     if this MMSI has >= 3 prior gaps in 7 days with similar duration
        and no other indicators ever fired:
        -> TRANSMITTER_FAULT, conf 0.5

  T6 UNEXPLAINED
     everything else. This is the ONLY class that contributes positive LLR.
```

`rationale` must record every test's computed values, including those that did not fire. The evidence card renders "considered and rejected".

### 5.3 Coverage model

Build offline from ≥72h of recorded AIS. For each h3 res-7 cell: `msg_per_vessel_hour = total_messages / (unique_mmsi × hours_observed)`. Normalize to `p_reception` against the 90th percentile cell. Cells with `sample_hours < 2` get `p_reception = NULL` and are treated as unknown, which routes to `ABSTAIN`, not to `UNEXPLAINED`.

---

## 6. Module: Jam-vs-spoof discriminator — **the core IP**

`integrity/discriminator.py`

This is the module the whole project is judged on. It gets the most tests.

### 6.1 GNSS interference layer

`environment/interference.py`

Two independent sources; both feed `interference_cell`.

1. **gpsjam.org** (ADS-B derived). Daily aggregated. Fetch, reproject to h3 res 5, store with `source='gpsjam'`. This is *independent of maritime data*, which is what makes it evidentially valuable — it cannot be contaminated by the AIS anomalies you're trying to explain.
2. **AIS-derived** (`source='derived_ais'`). Per h3 cell per 15-min window, the fraction of vessels whose messages show GNSS-degradation markers: `position_accuracy=0`, lat/lon at AIS default sentinels (91°/181°), `sog=102.3` (unavailable), erratic `cog` with steady `heading`.

Query interface:

```python
def interference_at(point: Point, at: datetime) -> InterferenceState:
    """Returns .index (0..1), .sources (which contributed), .confidence.
    If no data for the cell/window: .confidence = 0 -> caller routes to ABSTAIN.
    NEVER return 0.0 index for missing data. Missing ≠ clear. (P4)"""
```

### 6.2 Position Implausibility Score (PIS)

`integrity/implausibility.py`

Per vessel, over a sliding window `W` (default 30 min). Compute four sub-scores, each normalized 0..1:

```
A. KINEMATIC INFEASIBILITY
   For consecutive fixes (p_i, t_i), (p_{i+1}, t_{i+1}):
     required_speed = haversine(p_i, p_{i+1}) / (t_{i+1} - t_i)
   infeasible if required_speed > max_speed(ship_type) * 1.3
   score_A = fraction of transitions infeasible

B. LAND INTERSECTION
   fixes falling on land (coastline mask), excluding a 150 m buffer
   for berth/quay tolerance
   score_B = fraction of fixes on land

C. SELF-CONSISTENCY RESIDUAL
   Dead-reckon from p_i using reported (sog_i, cog_i) to predict p_{i+1}.
   residual_i = haversine(predicted, reported)
   score_C = normalized median residual over W

D. REPORT-INTERNAL CONTRADICTION
   |cog - heading| sustained > 45° at sog > 5 kn with rot ≈ 0
   score_D = fraction of window in contradiction

PIS = weighted sum, weights in thresholds.yaml (defaults .35/.25/.25/.15)
```

PIS answers *"is something wrong with this position?"* — it does **not** answer *whose fault it is*. That is §6.3 and §6.4. Keep these strictly separated in code; conflating them is the mistake every competitor makes.

### 6.3 Character classifier — noisy vs synthetic

`integrity/character.py`

Jamming and spoofing corrupt positions with **different signatures**. This is the physical insight the product rests on.

| Feature | Jamming (natural) | Spoofing (synthetic) |
|---|---|---|
| Fix scatter | High, unstructured | Low — often *too* low |
| Position jitter σ | Elevated vs vessel baseline | Near-zero, below GPS noise floor |
| Coordinate quantization | None | Frequent — values land on grid multiples |
| Δ between fixes | Irregular | Suspiciously constant |
| Track curvature | Erratic, physically incoherent | Smooth, physically *perfect* |
| Speed/course fields | Often default/unavailable sentinels | Populated and internally consistent |
| Failure mode | Degradation | Substitution |

Concrete tests:

```
C1 SUB-NOISE JITTER
   Over W, compute residual σ from a fitted constant-velocity model.
   GPS under normal conditions: σ ≈ 3–10 m.
   if σ < thresholds.character.sub_noise_sigma_m (1.5): SYNTHETIC signal

C2 GRID QUANTIZATION
   Take lat/lon fractional parts × 10^k for k in 3..6.
   Chi-square against uniform. Strong non-uniformity with mass on
   round values -> SYNTHETIC.

C3 CONSTANT-DELTA
   stdev(Δlat_i)/mean(|Δlat_i|) < 0.02 sustained over >= 10 fixes -> SYNTHETIC

C4 TELEPORT-WITH-COHERENCE
   A kinematically infeasible jump, but both segments internally clean
   (low σ, consistent sog/cog). Jamming does not produce clean-jump-clean;
   it produces noise. -> SYNTHETIC, strong.

C5 CIRCLE / RING SIGNATURE
   Fit a circle to fixes over W. If R² > 0.95 and radius is 0.5–5 nm and
   sog is inconsistent with the implied turn rate -> SYNTHETIC ("crop circle").

C6 FROZEN POSITION, ADVANCING TIME
   Position identical to sub-metre across >= 5 fixes while sog > 3 kn
   -> SYNTHETIC.

C7 NATURAL-NOISE MARKERS (evidence FOR jamming, i.e. exculpatory)
   position_accuracy flag flipped to low; sentinel values present;
   σ elevated AND unstructured (passes a runs test for randomness)
   -> NATURAL

character_score ∈ [-1, +1]   -1 = strongly natural/jamming, +1 = strongly synthetic
```

### 6.4 Neighborhood correlation — **the single most important test**

`integrity/neighborhood.py`

```
def neighborhood_verdict(mmsi, at) -> NeighborhoodResult:
    center = last trusted position of mmsi at time `at`
    peers  = vessels with >= 5 fixes in window W within radius R
             (thresholds.neighborhood.radius_nm, default 25)
             EXCLUDING mmsi itself
    require len(peers) >= thresholds.neighborhood.min_peers (default 6)
            else -> INSUFFICIENT_PEERS -> ABSTAIN, do not guess

    affected_fraction = |{p in peers : PIS(p) > pis_elevated (0.4)}| / |peers|
    interference      = interference_at(center, at)

    # The discrimination:
    if affected_fraction >= thresholds.neighborhood.regional_frac (0.35):
        return REGIONAL          # environment. exculpatory.
    if affected_fraction <= thresholds.neighborhood.isolated_frac (0.10)
       and interference.index < 0.3:
        return ISOLATED          # this hull alone. inculpatory.
    return AMBIGUOUS             # -> reduces confidence, may force ABSTAIN
```

Two guards, both mandatory:

- **Peer-set independence.** Peers must not be filtered by anything correlated with the subject (same operator, same flag, same convoy). Otherwise the test self-confirms.
- **Directional check.** If interference is directional (a jammer ashore), affected peers cluster by bearing/range from a point rather than uniformly. Compute the spatial distribution of affected peers; if it is strongly anisotropic, note it and widen R before concluding ISOLATED. A vessel can sit inside a narrow jamming lobe alone.

### 6.5 Identity validation

`integrity/identity.py` — pure functions, no I/O, trivially testable.

```
I1 MMSI structure: 9 digits; MID (first 3) in the valid ITU table;
   reserved ranges flagged (00MIDxxxx coastal, 111MIDxxx SAR aircraft,
   99MIDxxxx aids-to-nav, 98MIDxxxx craft-associated).
   A cargo ship broadcasting an aid-to-navigation MMSI is a hard indicator.

I2 IMO check digit: sum(d_i * (7-i)) for i in 0..5, mod 10 == d_7

I3 DUPLICATE MMSI: same MMSI, two positions, timestamps within 5 min,
   separation exceeding max achievable. Hard indicator, high LLR.

I4 IDENTITY CHURN: name / call sign / flag / ship_type changes for one
   MMSI over the retention window. Count and rate.

I5 DIMENSION CONTRADICTION: declared LOA (dim_bow+dim_stern) vs
   observed hull extent from camera (§7.4) or SAR. Requires an
   independent observation — do not fire on AIS alone.
```

### 6.6 Orchestration

```
def discriminate(mmsi, at) -> DiscriminatorResult:
    obs = assess_observability(mmsi, at)
    if obs is BLIND: return ABSTAIN(reason="no observability")

    pis  = implausibility(mmsi, at)
    if pis < thresholds.pis_floor (0.25):
        ident = validate_identity(mmsi)
        return TRUSTED if ident.clean else IDENTITY_ANOMALY

    char = character(mmsi, at)          # -1..+1
    nbhd = neighborhood_verdict(mmsi, at)
    intf = interference_at(pos, at)

    # Decision surface — deterministic, exhaustive, table-driven.
    # Implement literally as a table so it is auditable and testable.
    #
    #  neighborhood | character  | interference | -> verdict
    #  REGIONAL     | natural    | high         | ENV_DEGRADED  (strong exculpation)
    #  REGIONAL     | synthetic  | high         | ABSTAIN       (contradictory! flag for human)
    #  ISOLATED     | synthetic  | low          | POSITION_FABRICATED
    #  ISOLATED     | natural    | low          | ABSTAIN       (odd — possible narrow lobe)
    #  AMBIGUOUS    | *          | *            | ABSTAIN unless camera cross-check resolves (§7)
    #  INSUFFICIENT | *          | *            | ABSTAIN
```

Note the two `ABSTAIN` cells for contradictory evidence. Resist the urge to force a verdict there. Those cells firing visibly in the demo is a feature, not a gap — it is the system declining to guess.

---

## 7. Module: Camera bearing-rate cross-check

`vision/` — the differentiator no competitor has.

**Why it matters:** everything in §6 reasons about AIS using AIS. A camera is an *independent physical observation*. A radio message can lie about position; it cannot lie about the angle at which light arrives at a lens.

### 7.1 Pixel → bearing

Camera site config (`config/aoi.yaml`): lat, lon, height AMSL, true boresight bearing, and intrinsics `f_x, c_x` (from a one-off checkerboard calibration, or from FOV: `f_x = (W/2)/tan(HFOV/2)`).

```
bearing_obs = normalize360( bearing_boresight + degrees(atan2(u - c_x, f_x)) )
sigma_bearing = sqrt( sigma_calib² + (bbox_width_px/2 / f_x)² in degrees )
```

**Use bearing only.** Range from horizon-depression is available in the near field but is far more error-prone (needs precise camera height, refraction, sea state). Bearing degrades gracefully; range does not. Compute range if you like, but never let a verdict depend on it.

### 7.2 Association

For each visual track, gate candidate MMSIs whose AIS-predicted bearing from that camera falls within `3σ` at the same timestamp.

**Hard rule: if more than one AIS candidate falls in the gate, do not associate.** An ambiguous association that produces a confident verdict is the worst failure mode in this system — you would be accusing the wrong ship. Emit `association_conf` and require `> 0.8` before any evidence term is generated.

Unassociated visual tracks are recorded as `contact of interest`, never as `hostile`. They generate no verdict about any MMSI.

### 7.3 The cross-check

```
Observed:  θ_obs(t)  from visual track           -> dθ_obs/dt by linear fit over T
Predicted: from AIS (lat, lon, sog, cog) at t, propagate and compute
           bearing from camera                    -> dθ_pred/dt

residual = dθ_obs/dt - dθ_pred/dt
sigma_r  = sqrt(sigma_obs_rate² + sigma_pred_rate²)
z        = residual / sigma_r

Fire CAMERA_CONTRADICTION only if:
  |z| > thresholds.vision.z_threshold (4.0)        AND
  sustained over >= thresholds.vision.min_dwell_s (60)   AND
  association_conf > 0.8                            AND
  frame visibility >= thresholds.vision.min_visibility (0.5)
```

This is the strongest single term in the ledger. It proves *fabricated velocity*, not merely anomalous position — and it works at any range where the vessel is resolvable, with no range estimate needed.

### 7.4 Hull-extent check (secondary)

With an associated track and an approximate range, apparent hull length in pixels → estimated LOA. Compare with AIS declared dimensions. Fire `DIMENSION_CONTRADICTION` only when the discrepancy exceeds 40% and range confidence is adequate. Cheap, and visually convincing in a demo ("declared 24 m, observed ~180 m").

### 7.5 Visibility metric — mandatory (P4)

Per frame, compute a 0..1 visibility score from Laplacian variance (blur/fog), mean luminance (night without thermal), and horizon-line detectability. Store on every detection. Propagate into every verdict's `observability` field.

**A clean "no anomaly" from a blind camera must render as `BLIND`, never as `TRUSTED`.** This is the single most dangerous failure mode in the system. Write a test for it.

### 7.6 Demo data path

Real coastal EO feeds for this AOI are not obtainable. Build the pipeline on:
- Public maritime CV datasets (Singapore Maritime Dataset, SeaShips, MODD) for detector validation, and
- A **synthetic camera**: given a known AIS track and a placed virtual camera, render the ground-truth bearing series, add realistic noise, and inject a fabricated-track case.

Disclose this plainly (see §13). The *geometry and the statistics are real*; the photons are not.

---

## 8. Module: Evidence ledger

`evidence/ledger.py`

Accumulate log-likelihood ratios in decibans. `dB = 10 · log10(LR)`.

```python
@dataclass(frozen=True)
class EvidenceTerm:
    key: str                 # 'GAP_UNEXPLAINED', 'CAMERA_CONTRADICTION', ...
    db: float                # signed; negative = exculpatory
    category: Literal["OBSERVATION","INFERENCE","HYPOTHESIS"]
    summary: str             # human-readable, generated from a template
    source_refs: list[str]   # ids of raw records — MUST be resolvable
    computed_from: dict      # every input value used
```

All weights live in `config/evidence_weights.yaml`, whose hash is stored on every verdict. Never hard-code a weight.

Illustrative starting values — calibrate against retro-validation (§11), do not ship these unexamined:

```yaml
inculpatory:
  DUPLICATE_MMSI_SIMULTANEOUS:   +16
  CAMERA_CONTRADICTION:          +15
  DIMENSION_CONTRADICTION:       +12
  TELEPORT_WITH_COHERENCE:       +11
  SUB_NOISE_JITTER:               +8
  GRID_QUANTIZATION:              +8
  INVALID_MMSI_STRUCTURE:         +9
  INVALID_IMO_CHECKSUM:           +6
  GAP_UNEXPLAINED:                +7
  IDENTITY_CHURN_HIGH:            +5
  ISOLATED_ANOMALY:               +9
exculpatory:
  REGIONAL_INTERFERENCE_ACTIVE:  -11
  NEIGHBORHOOD_REGIONAL:         -12
  NATURAL_NOISE_SIGNATURE:        -7
  GAP_COVERAGE:                   -8
  GAP_SLOT_COLLISION:             -6
  GAP_DEFENSIVE_SILENCE:          -5
  GAP_STATIONARY_MOORED:          -9
  IDENTITY_FULLY_VALID:           -3
  PRIOR_CLEAN_HISTORY_30D:        -4
```

```
posterior_db = prior_db + Σ terms
posterior_p  = 1 / (1 + 10^(-posterior_db/10))
```

**Independence caveat — write this in the code comments.** LLR summation assumes conditional independence. `SUB_NOISE_JITTER` and `GRID_QUANTIZATION` are *not* independent; both are synthetic-generator artefacts. Group correlated terms into families and cap each family's contribution (`family_cap` in the config). Uncapped double-counting is how these systems become overconfident, and a sharp judge will ask.

---

## 9. API

### 9.1 Routes

```
GET  /api/health
GET  /api/vessels?bbox=&at=              -> VesselSummary[]  (mmsi, pos, verdict, posterior_p, observability)
GET  /api/vessels/{mmsi}                 -> VesselDetail
GET  /api/vessels/{mmsi}/card?at=        -> EvidenceCard      (§9.2)
GET  /api/vessels/{mmsi}/track?from=&to= -> GeoJSON LineString + per-fix trust flags
GET  /api/gaps?mmsi=&from=&to=           -> Gap[]
GET  /api/interference?bbox=&at=         -> h3 cells + index  (map layer)
GET  /api/cameras                        -> CameraSite[]
GET  /api/cameras/{id}/detections?at=    -> VisualDetection[]
GET  /api/queue?limit=20                 -> ranked non-TRUSTED verdicts
SSE  /api/stream                         -> verdict_changed | new_detection | interference_updated
POST /api/replay/load                    -> {window_id, t_start, t_end}  loads a golden window
POST /api/replay/seek                    -> {t}          deterministic clock control
GET  /api/replay/state                   -> {window_id, t, t_start, t_end, playing, rate}
POST /api/replay/play                    -> {rate}       1x / 10x / 60x
GET  /api/manifest?at=                   -> active transit_manifest rows
GET  /api/validation/report              -> §11 output
```

### 9.2 EvidenceCard — the product's actual output

```jsonc
{
  "mmsi": 273123456,
  "computed_at": "2026-07-19T21:14:03Z",
  "verdict": "ENV_DEGRADED",
  "posterior_db": -6.0,
  "posterior_p": 0.20,
  "observability": "DEGRADED",
  "headline": "Position unreliable — regional GNSS interference, not vessel behaviour.",
  "observations": [
    {"key":"PIS_ELEVATED","summary":"Position implausibility 0.62 over 30 min","refs":["ais_message:8812..","ais_message:8813.."]}
  ],
  "inferences": [
    {"key":"NEIGHBORHOOD_REGIONAL","db":-12,
     "summary":"14 of 31 vessels within 25 nm show the same degradation",
     "computed_from":{"affected_fraction":0.45,"peers":31,"radius_nm":25}}
  ],
  "considered_and_rejected": [
    {"key":"ISOLATED_ANOMALY","why":"affected_fraction 0.45 exceeds isolation threshold 0.10"},
    {"key":"SUB_NOISE_JITTER","why":"residual sigma 14.2 m — above GPS noise floor, consistent with natural degradation"}
  ],
  "limits": [
    "No camera coverage at this bearing at this time.",
    "gpsjam data for this cell is 6 h old."
  ],
  "weights_hash": "sha256:...", "code_version": "0.4.1", "inputs_digest": "sha256:..."
}
```

`considered_and_rejected` and `limits` are **required, non-empty** fields. Serialization must fail if they are empty. That constraint is the whole philosophy expressed as a schema.

### 9.3 Ranking for `/api/queue`

Not a threat score. Order by `posterior_p` desc, then by recency, then by observability (FULL before DEGRADED). `ABSTAIN` verdicts appear in a **separate section**, never merged into the ranked list — they are requests for human attention, not findings.

### 9.4 Replay scrubber

The challenge is scored on *which vessel, on what track, with what confidence*. A verdict rendered as a static badge is a claim. A verdict a judge can scrub backwards and forwards through is a demonstration. Build the control.

Requirements:

- A timeline bar spanning the loaded golden window, with play / pause and 1x / 10x / 60x rate.
- Seeking is **server-authoritative**: the UI posts `t`, the backend sets the replay clock, and all subsequent queries resolve against that `t`. Never let the frontend interpolate its own time — verdicts must come from the same code path in replay as in live (P5).
- Every panel is time-bound: map positions, verdict colours, the evidence card, and the interference layer all reflect `t`.
- Mark events on the bar — verdict transitions, gap open/close, camera contradictions — so a judge can jump straight to the interesting minute instead of hunting.
- Scrubbing backwards must produce **identical** verdicts to the forward pass over the same `t`. Add this to the determinism test (§12).
- Live mode is just replay with `t = now` and the source set to the live feed. One code path, two clocks.

### 9.5 Stubbed interfaces (define, do not implement)

`ThreatPrioritizer`, `ForensicPackager`, `ManifestSource`, `SarCrossCue`. Define the Protocol/ABC with docstrings so the boundary is visible in the architecture diagram, and raise `NotImplementedError`. This shows the judges the road without pretending you drove it.

---

## 10. Bounded LLM usage (Featherless)

`adapters/featherless.py`. Three uses. No others.

**L1 — NAVTEX parsing.** Unstructured warning text → structured JSON (type, coordinates, polygon, validity window). Constrained output schema, temperature 0. **Every parsed geofence is validated geometrically** (coordinates within AOI bounds, polygon closes, area plausible) before use; failures go to a manual-review queue, never into the live layer. A small model is sufficient.

**L2 — Explanation rendering.** Given a completed `EvidenceCard`, produce a plain-language paragraph for the watch officer. Input is the *already-computed verdict and terms*. The LLM may not add facts, may not alter the verdict, and its output is stored separately from the card. If the LLM is unavailable, fall back to template rendering — the system must be fully functional without it.

**L3 — Natural-language query → filter.** "Vessels that went dark within 5 nm of the corridor in the last 6 hours" → a validated, parameterized query object. Never raw SQL. Whitelist of fields and operators.

**Forbidden:** any LLM involvement in gap classification, PIS, character classification, neighborhood correlation, identity validation, association, or verdict assignment. Enforce architecturally — `integrity/` and `tracks/` must not import `adapters/featherless`. Add a test that asserts this.

Pitch line: *"We use a language model to read maritime warnings and to explain ourselves. We never use one to decide whether a ship is lying."*

---

## 11. Retro-validation harness

`validation/harness.py` — the highest credibility-per-hour work in the build.

`incidents.yaml`: labelled historical Black Sea cases from open reporting (strikes on merchant vessels, known STS events, documented spoofing episodes, and — critically — **at least three benign windows where the correct output is silence**).

```yaml
- id: BS-2026-07-19-golden-leo
  at: "2026-07-19T00:00:00Z"
  window_h: 24
  aoi: odesa_approach
  label: incident
  expect: { verdict_not: TRUSTED, lead_time_min_gte: 10 }
- id: BS-2026-05-quiet-window
  label: benign
  expect: { verdict: TRUSTED, max_non_trusted_fraction: 0.05 }
```

Harness replays each window through the full pipeline with the live clock disabled and reports:

- `precision@10` on the non-TRUSTED queue
- **`false_positive_rate_on_defensive_silence`** — the Black-Sea-specific metric, and the one that proves you understood this sea. Report it prominently.
- median lead time on incident windows
- calibration: Brier score + reliability diagram over posterior_p
- `abstain_rate` — should be non-trivial; an abstain rate near zero means the thresholds are overconfident

Ship the report as a static page at `/validation`. Include at least one case where the system **correctly stays quiet**, and say so from the stage.

---

## 12. Testing requirements

Minimum bar before the demo:

- **Property tests (hypothesis)** on `evidence/ledger.py`: LLR summation is order-independent; family caps hold; posterior stays in [0,1].
- **Golden-case tests** on `discriminator.py`: hand-built fixtures for each row of the §6.6 decision table, including both `ABSTAIN` rows.
- **Synthetic spoof injector** (`tests/synth/`): take a real recorded track and programmatically inject each C1–C6 signature. Assert detection. This is also your demo generator.
- **Blindness test**: feed a black/fogged frame sequence; assert verdict is `BLIND`/`ABSTAIN` and never `TRUSTED`.
- **Association ambiguity test**: two AIS candidates in one bearing gate → assert no evidence term is emitted.
- **Import-boundary test**: assert `integrity/` and `tracks/` do not import `adapters.featherless` or `ultralytics`.
- **Replay determinism test**: same golden window + same config hash → byte-identical verdict set. Run twice in CI.
- **Offline test**: `docker compose -f docker-compose.offline.yml up` with no egress; assert the demo scenario completes.

---

## 13. Disclosure — build this into the UI

A `/about/provenance` page, and a badge on every card, stating:

**Real:** AIS ingest and tracks, gap classification, coverage model, gpsjam interference layer, all implausibility/character/neighborhood mathematics, identity validation, the ledger, the UI, the retro-validation.

**Simulated:** the coastal camera feed and its calibration; injected spoofing cases; some vessel metadata.

**Unavailable, and stated as such:** satellite AIS, coastal radar, the real caravan manifest, live SAR tasking.

Overclaiming here is a safety problem, not just a credibility one. The disclosure page is part of the product, not a disclaimer.

---

## 14. What actual fielding would require (the honest slide)

Do not claim these are done. Listing them accurately is what makes the "production grade" claim defensible rather than hollow.

- Independent calibration of every LLR against a labelled corpus far larger than the retro-validation set, with periodic recalibration
- Formal false-positive budgeting agreed with the end user, with the operating point chosen by them, not by the developer
- Authenticated multi-user access, per-operator audit trail, role separation
- Signed builds, reproducible container images, SBOM
- Data retention and deletion policy — this system stores vessel movement data with real-world consequences for real crews
- An adversarial review: how does someone who knows this system exists defeat it? (Answer: co-ordinated multi-hull spoofing defeats §6.4. Document that.)
- Independent verification of the camera geometry against surveyed ground truth
- Human-factors testing with actual watch officers, measuring alert fatigue, not accuracy

---

## 15. Build order

Camera moved early on purpose. Challenge #2's literal ask is **fuse EO + AIS** — shipping AIS-only answers a different question. The camera work in phase 6 is *trigonometry, not computer vision*: it does not depend on YOLO, a real feed, or a trained detector, so there is no reason for it to sit late. The YOLO detector is a separate, cuttable concern (phase 11).

| Phase | Deliverable | Done when |
|---|---|---|
| 1 | Compose up: Postgres+PostGIS, Redis, FastAPI skeleton, Next.js shell | `/api/health` green, empty map renders |
| 2 | AIS ingest + `ais_message` writes + **golden window recorded and committed** | 6 h of real Black Sea AIS in `data/golden/`, replayable |
| 3 | Track builder + kinematics + map showing live tracks | Tracks render, click shows raw fixes |
| 4 | Coverage model + density + **synthetic manifest table** + **gap classifier** | Gaps visible on track, each with a class and a reason; `DEFENSIVE_SILENCE` fires against manifest, not inference |
| 5 | **Interference layer** (gpsjam + AIS-derived), as a map layer | Toggleable heatmap over the AOI |
| 6 | **Camera geometry + synthetic camera + bearing-rate cross-check** | z-statistic drives a `CAMERA_CONTRADICTION` term on a known-fabricated track |
| 7 | PIS + character + neighborhood + **discriminator** + ledger | Decision table fully covered by tests |
| 8 | **Evidence card** API + UI drawer, incl. considered-and-rejected | Card renders for a REGIONAL and an ISOLATED case |
| 9 | **Replay scrubber** in the UI over the golden window | Judge can drag a timeline and watch verdicts change |
| 10 | Synthetic spoof injector + the demo scenarios | All four scenes (§16) fire reliably from replay |
| 11 | YOLO detector on real clips, replacing synthetic detections | Detections render with bearings; falls back to synthetic cleanly |
| 12 | Retro-validation harness + `/validation` page | Report generates, includes a correct-silence case |
| 13 | LLM: NAVTEX parse, card explanation, provenance page | Works, and works when disabled |
| 14 | Offline profile verified, demo rehearsed from replay | Network unplugged, full run completes |

**Cut order under time pressure:** 13 → 11 → 12 → 5 (AIS-derived half only).

**Never cut, in priority order:**
1. The gap classifier's exculpatory path
2. The `considered_and_rejected` field on every card
3. The `ABSTAIN` verdict, firing visibly
4. The replay scrubber — the challenge is scored on *"which vessel, on what track, with what confidence"*, and a track you cannot scrub through is a claim, not a demonstration
5. The camera cross-check — it is the EO half of "fuse EO + AIS"
6. Offline replay

Phase 11 (real YOLO) is *not* on that list. The synthetic camera satisfies the challenge; the detector is polish.


---

## 16. Demo scenario — build the code to serve this

**Scene 1 — the honest picture.** Live AOI, corridor overlay. A large fraction of merchant contacts are silent. State the base rate out loud: dark is normal here.

**Scene 2 — the system declines to cry wolf.** A bulk carrier's reported position is implausible. Interference layer is hot; 14 of 31 peers show the same degradation; character is natural. Verdict: `ENV_DEGRADED`. Card shows `ISOLATED_ANOMALY` in *considered and rejected*, with the number that rejected it.

**Scene 3 — the system fires.** Same area, same minute. One hull: peers clean, interference low, sub-noise jitter, grid-quantized coordinates, and the camera's measured bearing rate contradicts its broadcast course at z = 6.3. Verdict: `POSITION_FABRICATED`, +21 dB. Every term clickable to raw records.

**Scene 4 — the system says "I don't know".** Contradictory evidence: regional interference active but character reads synthetic. Verdict: `ABSTAIN`, escalated to the watch officer as a question, not a finding.

**Scene 5 — retro-validation.** "On 19 July 2026 our queue would have surfaced this vessel at this time. And in this benign window, it correctly said nothing."

**Closing line:** *"Every maritime AI platform on the market would flood an Odesa watch officer with false alarms, because they all assume dark means suspicious and a bad position means lying. We built the layer that makes the picture trustworthy — and when the data can't support a call, we say so instead of guessing."*