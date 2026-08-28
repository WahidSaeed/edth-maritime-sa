# Maritime Situational Awareness — Build Plan

**Challenge:** EDTH Hamburg #02 — Guarding the Maritime Approaches

## 1. Product in one sentence

An operator tool that fuses a coastal/vessel EO camera feed with the live AIS picture to produce a **ranked queue of vessels of concern near critical infrastructure**, each with an evidence card (track, indicators, confidence, recommended action) that a watch officer can hand to a patrol boat.

Buyer: port authorities, offshore wind & submarine-cable operators, coast guards, marine insurers. Right-now pain: **cable/pipeline protection in the Baltic & North Sea** — perfect fit for a Hamburg demo.

## 2. Scope discipline (read first)

- **Do not** build a MarineTraffic clone. A generic AIS map reads as trivial to judges.
- The defensible IP is: **fusion + anomaly detection + ranking + evidence-grade explainability.**
- Pick one narrow AOI: the **German Bight / Elbe approach**. Bounded geometry makes camera geolocation tractable and demos legible.
- Challenge explicitly rewards *"which vessel, on what track, with what confidence"* and *"limitations stated plainly"* — lean into calibrated confidence and honest disclosure of what's simulated.

## 3. Data sources (all hackathon-feasible)

| Need | Source | Notes |
|---|---|---|
| Live AIS | **Kystverket (Norway)**, **DMA (Denmark)**, **Digitraffic (Finland)** open feeds; `aisstream.io` (free key) | Open Nordic feeds need no key, cover Baltic/North Sea. Record a golden 3-hour window early as demo fallback. |
| Critical infra layers | **EMODnet Human Activities** GeoJSON: submarine cables, pipelines, wind farms, anchorages | Real North Sea / Baltic layers. |
| Coastline / land mask | OpenStreetMap / Natural Earth | For "position on land" checks. |
| EO video | Recorded ship footage (YouTube harbor cams, windy.com webcams) **or** synthetic render from AIS positions with an injected dark contact | Camera feed is the honest "simulated" component. |
| Vessel detector | YOLO fine-tuned on **Singapore Maritime Dataset** / **SeaShips** | Off-the-shelf `ultralytics`. |
| Sanctions / shadow fleet | **OpenSanctions** vessel dataset (free) | MMSI/IMO match, flag-of-convenience, prior dark events. |
| Dark-ship cross-cue (stretch) | **Sentinel-1 SAR** via Copernicus | Real offshore dark-vessel technique — big credibility. |

## 4. Core analytics — the IP

**A. AIS track engine**
Normalize messages -> per-MMSI tracks -> interpolate gaps -> derive SOG/COG/ROT -> flag signal gaps.

**B. Dark-vessel detection (fusion)**
YOLO detection -> geolocate (bearing-only association within a gate, or range estimate from horizon in the bounded AOI) -> try to associate with nearest AIS track. **Unassociated visual contact = dark vessel.**

**C. AIS spoofing / identity anomalies**
- Kinematic: teleport jumps, impossible speed/turn rate, position on land
- Identity: duplicate MMSI broadcasting simultaneously, invalid MMSI range, name/flag/callsign churn
- Consistency: reported SOG vs track-derived SOG
- GPS-spoof signatures: "crop-circle" loops, frozen position with live timestamps, known spoof hotspots
- **Went dark on approach** to a geofence

**D. Behavioural anomalies near critical infra**
- Geofence buffers around cables / pipelines / wind farms / anchorages / port entrance
- Loitering: low SOG + high dwell time inside buffer
- **Slow transit directly over a cable corridor** (anchor-drag risk)
- **Rendezvous**: two vessels converging, matched low speed, close range, outside an anchorage -> possible ship-to-ship transfer (shadow fleet)
- Vessel-type vs behaviour mismatch (fishing vessel parked on a pipeline)
- Repeated passes / course into restricted zone

**E. Threat scoring**
Weighted sum of triggered **indicators** -> ranked queue. Each indicator retains a pointer to its raw evidence and a timestamp. Score is decomposable, never a black box.

**F. Evidence-grade output**
Per-contact report: track polyline (gaps highlighted), indicator timeline, camera stills, raw AIS records, combined + per-indicator confidence, recommended action. Export **JSON + PDF**, hash per report, immutable event log, operator dismiss-with-reason (feeds threshold tuning).

## 5. Architecture

```
Open AIS feeds --> Ingest worker (Python) --> Postgres/PostGIS + Redis (latest positions, pub/sub)
Video / synthetic --> Vision service (FastAPI + YOLO) --> detections
                                    |
                        Fusion + rules engine (Python) --> contacts, indicators, scores
                                    |
                          API (FastAPI or Next route handlers)
                                    |
                    Next.js + MapLibre/deck.gl frontend (live map, queue, evidence drawer, replay scrubber)
```

**Stack:** Python 3.12, FastAPI, shapely/geopandas, `ultralytics` YOLO, OpenCV, scikit-learn (light anomaly clustering only). Postgres+PostGIS (Neon via Vercel Marketplace), Redis (Upstash). Next.js 15 App Router, MapLibre GL + deck.gl, Tailwind + shadcn/ui, TanStack Query, SSE/WebSocket for live updates.

**Deploy:** frontend + API on Vercel; run the persistent AIS/vision workers locally (or Fly/Railway) for the demo — a long-lived feed consumer doesn't belong in a serverless function.

## 6. Timeline — 48h, team of 4

Roles: **Ingest/Data / Vision / Fusion+Rules / Frontend** (pitch shared).

| Window | Milestone |
|---|---|
| 0-4h | Lock scope + AOI, repo up, DB schema, **AIS flowing and stored**, EMODnet infra layers loaded, YOLO running on one clip |
| 4-12h | AIS track builder; live vessels + geofences on the map; vision detections on map; contact model |
| 12-20h | Anomaly detectors v1 (dark-vessel association, kinematic spoof, loiter-on-cable, rendezvous); threat score; alert queue UI |
| 20-28h | Evidence drawer (indicator timeline + raw AIS + camera crop); **replay scrubber over a scripted incident window** |
| 28-36h | OpenSanctions + shadow-fleet heuristics; spoof-hotspot logic; score calibration; PDF/JSON export |
| 36-44h | End-to-end scripted demo scenario; harden; deploy; rehearse pitch |
| 44-48h | Buffer, deck, submission |

## 7. Demo script (3 min)

1. Operator view: German Bight, ~200 **real** live vessels, cable/pipeline/wind-farm layers.
2. Top alert: *"Tanker RESOLUTE — 78% — loitering over pipeline corridor, 22-min AIS gap on approach, flag Gabon, prior dark event."* Click -> evidence card: track with the gap highlighted, indicator timeline, camera still showing a hull where AIS shows nothing.
3. Second alert: **rendezvous** — two vessels, 0.8 kn matched speed, 120 m apart, outside any anchorage -> possible STS transfer.
4. Third: **spoofing** — a vessel teleports 40 nm while a second contact broadcasts the same MMSI.
5. Export the evidence PDF: *"this is what the watch officer files and hands to the patrol boat."*
6. Close: *"200 vessels, 3 patrol boats — the queue tells you where to aim them."*

## 8. Real vs simulated (disclose honestly)

- **Real:** AIS ingest, tracks, EMODnet geofences, all anomaly math, OpenSanctions matching, UI, reports.
- **Simulated:** the EO camera feed and its geolocation accuracy, some vessel metadata. State this on a slide — the challenge rewards it.

## 9. Pitfalls

- Camera geolocation is genuinely hard -> keep the AOI a narrow lane, prefer bearing-only association.
- Open AIS feeds are flaky -> record a golden window on day one.
- PostGIS track x geofence joins get slow -> pre-buffer geofences, spatial-index, downsample track points.
- Resist ML anomaly detection -> rule-based + simple stats is more explainable and demo-safe.

## 10. Stretch (in priority order)

1. Sentinel-1 SAR cross-cue for true offshore dark-ship detection.
2. Mock coastal-radar track input -> genuine three-way fusion.
3. Patrol-asset optimizer: given N boats + the ranked queue, suggest intercept assignments.
4. Per-vessel pattern-of-life baseline + deviation.

## Appendix: the five EDTH Hamburg challenges

1. **The Unjammable Drone at 50-100 km** — passive detection + physical/software defeat of fiber-optic FPV drones.
2. **Guarding the Maritime Approaches** — fuse EO + AIS for port/approach situational awareness; evidence-grade output. *(chosen)*
3. **Countering a State Disinformation Campaign** — detect fabricated content + false claims + coordinated amplification, fast.
4. **Protecting a Critical Site From Small Drones** — affordable layered detect-classify-alert for one fixed site.
5. **Last-Metre Defense** — terminal-layer defeat of a small drone with no working radio link.
