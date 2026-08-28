# Maritime Situational Awareness — Build Plan (Ukraine / Black Sea)

**Challenge:** EDTH Hamburg #02 — Guarding the Maritime Approaches
**Pivot:** Greater Odesa approaches and the Ukrainian maritime corridor, instead of the Baltic cable case.

---

## 0. Why the pivot changes the design (read this before anything else)

The Baltic version of this plan assumed a peacetime-ish grey zone: cooperative merchant traffic broadcasting AIS, a small number of bad actors going dark or spoofing, and a patrol boat as the scarce asset. **None of those assumptions hold in the Black Sea in 2026.** Three inversions drive the whole redesign:

**1. Going dark is normal and often defensive.**
In the Odesa approach, merchant masters switch AIS off *to avoid being targeted*. A Baltic-style detector that scores "dark = suspicious" would flag every friendly ship in the corridor and miss the actual threat. The cooperative-track source cannot be AIS. It has to be the **declared transit manifest** — Ukraine already runs a caravan/convoy formation process where ports and the military coordinate which ships sail when. That manifest is your ground truth; AIS is a noisy, partially-adversarial secondary.

**2. The threat is to shipping, not from it.**
Ships are being hit. Ukrainian prosecutors in Odesa reported 28 commercial vessels struck in a single month in mid-2026; the bulk carrier *Golden Leo* was struck in open water off Odesa on 19 July 2026 and sank, with around ten dead. On 22 July 2026, for the first time since the corridor opened in August 2023, not a single ship entered Greater Odesa. Traffic has since limped back to roughly three or four ships a day. The scarce asset being allocated is therefore **not** a boarding team. It is a departure slot, an air-defence sortie, an escort, a minehunter, a route change, or a warning to a master.

**3. The binding constraint is insurance, not detection.**
Ships stopped calling because owners and underwriters repriced the risk, not because anyone failed to see the threat. Freight costs roughly doubled and exports fell by about a third. That means the highest-value output of this tool is a **defensible, per-transit risk record** that an underwriter, a shipowner, and a prosecutor can all use. Evidence-grade output stops being a nice-to-have judging criterion and becomes the product.

Everything below follows from those three points.

---

## 1. Product in one sentence

An operator tool for the Greater Odesa approaches that fuses coastal EO/thermal, the declared transit manifest, and a degraded AIS picture into a **ranked queue of contacts of concern**, each with an evidence card — track, indicators, confidence, recommended protective action — plus a **post-incident forensic package** when a merchant vessel is attacked.

**Two modes, one data model:**
- **Watch mode** — live prioritisation: which contact gets the scarce escort, air-defence coverage, warning, or departure hold.
- **Forensic mode** — replay the minutes around an incident and produce a signed evidence package for insurers, the IMO, sanctions authorities, and war-crimes prosecutors.

Forensic mode is the differentiator. Most teams will build only watch mode.

**Buyers:** Ukrainian Navy and the Maritime Guard of the State Border Guard Service; Ukrainian Sea Ports Authority (USPA), which runs the caravan plan; war-risk underwriters and the Unity facility; P&I clubs; shipowners and charterers; Romanian, Bulgarian and Turkish authorities operating the Black Sea MCM Task Group.

---

## 2. Scope discipline

- **Do not** build a MarineTraffic clone. A generic AIS map reads as trivial, and in the Black Sea it is also *wrong*, because a third of the relevant traffic isn't on it.
- The defensible IP is **fusion under an unreliable-AIS assumption + threat prioritisation against time-to-impact + evidence-grade forensic packaging.**
- **Primary AOI:** the Greater Odesa approaches (Odesa, Chornomorsk, Pivdennyi) and the first leg of the declared corridor southwest along the coast.
- **Secondary AOI (EO testbed):** the Danube ports at Izmail and Reni. Bounded river geometry makes camera geolocation genuinely tractable rather than hand-waved, so build and calibrate the vision pipeline here and demo the maritime picture in Odesa. Danube throughput is down sharply in 2026, so treat it as a lab, not the pitch.
- **Explicitly out of scope:** fire control, weapon cueing, engagement recommendations. See §11.

---

## 3. Data sources

### 3.1 Vessel position and identity

| Need | Source | Notes |
|---|---|---|
| Live AIS | `aisstream.io` (free key, global WebSocket) | Primary live feed. Black Sea coverage is sparse and terrestrial-receiver dependent — treat gaps as normal, not as signal. |
| AIS derived events | **Global Fishing Watch API** (free, register) | Ships you don't have to compute yourself: AIS gap events, loitering events, encounters (STS), port visits. Covers the Black Sea. Big time-saver. |
| Historical AIS | GFW public datasets; Danish DMA / NOAA Marine Cadastre for *algorithm development only* (wrong sea, right format) | Use foreign historical data to build and unit-test the track engine, then run live on Black Sea. |
| Satellite AIS | Spire / Kpler / Windward (commercial) | Ask for a hackathon key; several vendors grant them. Don't build the plan around it. |
| Declared transit manifest | Synthesise from USPA corridor reporting + published arrival/departure notices | **The cooperative-track source.** Model it as a first-class table, not a whitelist afterthought. |

### 3.2 Non-cooperative detection

| Need | Source | Notes |
|---|---|---|
| SAR dark-ship detection | **Copernicus Data Space Ecosystem** — Sentinel-1 GRD, free, full Black Sea | Promote from "stretch" to **core**. Works at night and through cloud, and does not care whether AIS is on. This is the honest answer to a sea where everyone is dark. |
| Optical satellite | Sentinel-2 (free), Planet/Umbra (ask for trial keys) | Lower revisit, good for port-state and STS confirmation. |
| SAR detector reference | **xView3** dataset and published baselines | Purpose-built for dark-vessel detection in SAR. Don't train from scratch; adapt. |
| EO vessel detector | YOLO / RT-DETR fine-tuned on **Singapore Maritime Dataset**, **SeaShips**, **SeaDronesSee**, **MaSTr1325/MODD** | SeaDronesSee and MODD matter here — small, low-freeboard objects near the horizon. |
| Thermal / night imagery | Public thermal maritime datasets; failing that, synthesise | Attacks come at night. A daylight-only demo is a weak demo. |

### 3.3 Environment, infrastructure, and hazards

| Need | Source | Notes |
|---|---|---|
| Corridor geometry, mine danger areas, restricted zones | Ukrainian Navy corridor declarations; **NAVTEX / navigational warnings**; Turkish and Romanian NAVAREA III broadcasts | Parse NAVTEX text into geofences. Underrated, free, and directly operational. |
| Drifting mine reports | NAVTEX warnings, Turkish/Romanian/Bulgarian MCM Task Group notices | Feeds the floating-object watch mode. |
| Ports, anchorages, offshore structures | **EMODnet Human Activities**, OpenSeaMap, OSM | Black Sea coverage is thinner than the North Sea — verify before relying on a layer. |
| Offshore gas platforms (Boyko Towers / Chornomornaftogaz) | OSM + open reporting + Sentinel imagery | Real contested infrastructure in the AOI; good geofence content. |
| GNSS interference environment | **gpsjam.org** (ADS-B derived), published Black Sea interference studies | **Critical.** See §4.C — without this layer you will misclassify ambient jamming as adversarial spoofing. |
| Currents and wind | Copernicus Marine Service (free), Open-Meteo Marine | Needed to discriminate a drifting mine or debris from a propelled contact. |
| Coastline / land mask | Natural Earth, OSM | Position-on-land checks. |

### 3.4 Identity, sanctions and attribution

| Need | Source | Notes |
|---|---|---|
| Sanctions and shadow fleet | **OpenSanctions** (free, vessel entities with MMSI/IMO) | EU/UK/US designated tankers, ownership, flag history. |
| Ukraine-specific vessel designations | **NACP "War & Sanctions" portal** (`sanctions.nazk.gov.ua`) | Has a dedicated vessels section including ships tied to stolen grain and sanctions evasion. Ukraine-specific and free. |
| Shadow-fleet analysis | **KSE Institute** oil price cap / shadow fleet datasets | Good for prior-risk weighting by hull. |
| Crimean and Azov port monitoring | **BlackSeaNews** vessel-by-vessel monitoring | Long-running open-source record of calls at occupied ports. |
| Identity validation | Offline: IMO check-digit algorithm, MMSI MID table, reserved-range table | Free, instant, catches fabricated identities with no external call. |
| Incident ground truth | Odesa prosecutor's statements, IMO circulars, maritime trade press, USPA releases | Build a labelled incident set for retro-validation. See §8. |

---

## 4. Core analytics — the IP

### A. Track engine under unreliable AIS

Normalise messages → per-MMSI tracks → interpolate → derive SOG/COG/ROT → classify every gap. The classification is the point: a gap is one of *receiver-coverage*, *slot collision in dense traffic*, *deliberate defensive silence by a manifested ship*, or *unexplained*. Only the last is an indicator. Encode the first three as explicit exculpatory evidence so they appear in the report.

### B. Non-cooperative contact detection

EO/thermal detection → bearing from pixel (`θ = θ_cam + atan((u − c_x)/f_x)`) → range from horizon depression angle in the near field → gate against manifested and AIS tracks → **unassociated contact = contact of interest**, not automatically "hostile". Cross-cue with the most recent Sentinel-1 pass for offshore contacts beyond camera range.

Prefer bearing-only association. It is the measurement you can actually trust, and it degrades gracefully.

### C. Spoofing versus jamming — the Black Sea discriminator

This is the analytic that will separate you from every other team, and it is Ukraine-specific.

The Black Sea has one of the world's densest GNSS interference environments. A naive spoof detector fires on nearly every vessel, all day. You need to separate:

- **Ambient GNSS denial** — a whole *region* of tracks degrading together, correlated with the interference layer and with independent ADS-B evidence, affecting friendly and neutral vessels indiscriminately. Not an indicator. Downweight, and annotate the contact as "position unreliable, environment-attributed".
- **Adversarial identity spoofing** — a *single* hull's identity behaving impossibly while its neighbours are fine: duplicate MMSI broadcasting simultaneously in two places, invalid MMSI/IMO structure, name-flag-callsign churn, declared dimensions contradicted by observed hull size.
- **Adversarial position spoofing** — synthetic-looking tracks: zero GPS jitter, grid-quantised positions, teleport jumps, circular "crop-circle" signatures, frozen position with advancing timestamps.

**The strongest single test:** measure bearing rate dθ/dt from a fixed camera and compare it with the bearing rate predicted by the vessel's reported position, COG and SOG. No range estimate is needed, it works at long range, and it proves a fabricated velocity rather than merely suggesting one.

### D. Threat behaviours in the Odesa approach

Ranked by how much they matter in this AOI:

1. **Small, fast, low-freeboard contact closing on a port or an anchored merchant** — no AIS, high closing rate, often at night, often outsized wake relative to hull. Detect the **wake**, not the hull; it is the larger and more persistent signature. Minutes matter, so this dominates the queue whenever it fires.
2. **Manifested merchant deviating from the declared corridor** — especially toward a charted mine danger area or a NAVTEX-warned box. Action is a warning to the master, not a patrol.
3. **Drifting object with no propulsion signature** — track velocity matches the local current and wind vector, no wake, tiny cross-section, no AIS. Candidate drifting mine or debris. Feeds a hazard warning, not a threat alert.
4. **Pre-attack loitering or repeat survey** near port approaches, anchorages, or offshore platforms.
5. **Ship-to-ship transfer outside a designated anchorage** — two tracks within ~100 m, matched near-zero speed, sustained. Shadow-fleet cargo laundering, including off occupied ports.
6. **Gap-then-reappear at an occupied port** — the stolen-cargo pattern: a hull goes silent, is absent for a plausible round trip to Sevastopol, Berdiansk or Mariupol, and reappears. SAR and the BlackSeaNews record corroborate.
7. **Loitering over cable, pipeline or platform corridors** — the Baltic case, still real in the Black Sea, just no longer the headline.

### E. Prioritisation — the scarce-asset decision

Not a weighted sum of flags. Rank on expected harm prevented per asset-hour:

```
priority ∝ P(threat) × Consequence(what is exposed) × P(protective action works | act now)
           × InformationGain(acting)  /  cost of the asset
```

Components that matter here specifically:

- **Time-to-irreversibility dominates.** A fast unidentified contact eight minutes from an anchored merchant outranks a sanctioned tanker doing an STS three hours away. Treat the queue as a deadline-scheduling problem, not a scoreboard.
- **Consequence is people and hulls, not just cargo.** A loaded merchant with 20 crew alongside a berth is a different consequence class from an empty anchorage.
- **Feasibility gate.** Never rank a contact no available asset can affect in time. Ranking things nobody can act on is how operators learn to ignore your tool.
- **Action type is part of the output.** The recommendation should name the *cheapest sufficient* response: warn the master, hold the departure, re-route within the corridor, request air-defence coverage, task a patrol. Recommending "send a boat" for everything is a failed product.
- **Restraint term.** Penalise repeat alerts on a hull already cleared, and contacts already covered.

### F. Evidence ledger

Accumulate log-likelihood ratios rather than adding weights, and report in decibans:

```
prior: flag, ownership, sanctions match, prior dark events   +5 dB
declared length 24 m, observed hull ~180 m                  +14 dB
unexplained silence entering the approach                    +8 dB
region-wide GNSS interference active (exculpatory)           −7 dB
manifested transit, master contactable (exculpatory)        −12 dB
------------------------------------------------------------------
posterior                                                    +8 dB ≈ 0.86
```

Each term is separable, individually challengeable, and points back to a raw record. It also gives exculpatory evidence a natural home, which is what makes a report survive scrutiny rather than merely sound confident.

### G. Forensic package (the differentiator)

On an incident — a strike, a near-miss, a suspected mine contact — assemble automatically:

- full track of the victim vessel with gap provenance
- every contact within N nm in the preceding hour, with their own tracks and identity status
- camera and thermal stills with hashes and sensor metadata
- GNSS interference state at that time and place
- NAVTEX warnings in force
- the nearest Sentinel-1 pass before and after
- timeline of indicators, with the evidence ledger
- an explicit contra-evidence section
- a statement of limits and everything the system could not determine

Export in four shapes for four consumers: underwriter/P&I claim pack, IMO/flag-state incident report, sanctions designation dossier, and prosecutorial evidence bundle. Sign each, hash the raw evidence, keep an append-only log.

---

## 5. Architecture

```
aisstream / GFW  ─┐
NAVTEX parser    ─┤
Sentinel-1 (CDSE)─┼─▶ Ingest workers (Python) ─▶ Postgres/PostGIS + Redis
Manifest import  ─┤                                     │
gpsjam / weather ─┘                                     │
                                                        │
EO + thermal (RTSP/file) ─▶ Vision svc (FastAPI+YOLO) ──┤
                                                        ▼
                          Fusion + rules engine ─▶ contacts, indicators, LLR scores
                                                        │
                                        ┌───────────────┴───────────────┐
                                        ▼                               ▼
                                  Watch mode API                 Forensic packager
                                        │                               │
                          Next.js + MapLibre/deck.gl          signed JSON + PDF ×4
                          (map, queue, evidence drawer,       + Delta-compatible export
                           replay scrubber)
```

**Stack:** Python 3.12, FastAPI, shapely/geopandas, `pyais`, `ultralytics`, OpenCV, rasterio/`sentinelhub` for CDSE. Postgres+PostGIS, Redis. Next.js 15, MapLibre GL + deck.gl, Tailwind + shadcn/ui, TanStack Query, SSE for live updates.

**Two deployment profiles — say this out loud in the pitch:**
- *Demo profile:* frontend and API on Vercel, workers local. Fine for judging.
- *Field profile:* single box, on-premises, offline vector tiles, no cloud dependency, tolerant of Starlink-grade intermittency and power cuts, degrades to a local-only picture when links drop. A war-zone tool that needs a cloud round-trip is not a war-zone tool. Ship a `docker compose up` that runs with the network unplugged.

**Localisation:** Ukrainian-first UI with English toggle. Cheap, and it signals you thought about the actual operator.

**National integration:** export to **Delta**, Ukraine's situational awareness system, as the target integration path rather than EU CISE/SafeSeaNet. Also worth naming: EU MARSUR, NATO MARCOM, and the Black Sea MCM Task Group for hazard sharing.

---

## 6. Timeline — 48h, team of 4

Roles: **Ingest/Data / Vision / Fusion+Rules / Frontend** (pitch shared).

| Window | Milestone |
|---|---|
| 0–4h | Lock AOI, repo, DB schema. **AIS flowing and stored.** Corridor + mine-danger geofences loaded. NAVTEX parser stub. YOLO running on one clip. Record a golden 6-hour AIS window immediately. |
| 4–12h | Track engine with gap classification. Manifest table + synthetic manifest for the demo window. Live map with corridor, geofences, contacts. Vision detections with bearing. |
| 12–20h | Detectors v1: unassociated-contact, corridor deviation, STS, loiter. GNSS interference layer wired in. LLR scoring. Ranked queue UI. |
| 20–28h | Evidence drawer: indicator timeline, raw AIS records, camera crop, exculpatory section. **Replay scrubber over a scripted incident window.** |
| 28–36h | Forensic packager + the four export shapes. OpenSanctions and NACP matching. Sentinel-1 cross-cue on one pre-fetched scene. Calibration pass. |
| 36–44h | End-to-end scripted scenario, retro-validation run (§8), harden, deploy, rehearse. |
| 44–48h | Buffer, deck, submission. |

**Cut list if you fall behind, in order:** Sentinel-1 cross-cue → three of the four export shapes → thermal → STS detector. Never cut the exculpatory-evidence path or the replay scrubber; they are what the challenge is actually scored on.

---

## 7. Demo script (3 min)

1. **The honest picture.** Greater Odesa approaches, live traffic, declared corridor, mine danger areas. Point out that a large share of the merchant contacts are running silent *on purpose*. "In the Baltic, dark means suspicious. Here, dark means the master is trying not to be killed. Any tool that scores it the other way is useless in this sea."
2. **Priority 1 — fast unidentified contact.** Night thermal, no AIS, no manifest entry, closing on an anchored merchant. Wake signature, closing rate, seven minutes to CPA. Recommended action is a warning and air-defence cue, not a patrol. Show the time-to-impact driving the queue.
3. **Priority 2 — spoof versus jam.** A bulk carrier's reported position is 2 nm off its observed bearing. The system checks the regional interference layer, sees ambient denial affecting fourteen other tracks, and **downgrades it** with an exculpatory note. Then a second vessel fails the same test while its neighbours are clean, and gets upgraded. This is the moment that wins the room: show the system declining to cry wolf.
4. **Priority 3 — sanctions, not urgency.** Shadow-fleet tanker doing an STS outside any anchorage, OpenSanctions and NACP hits, gap-then-reappear pattern. No asset dispatched; a dossier is generated.
5. **Forensic mode.** Scrub back over a real historical strike window. Produce the evidence package. Open the underwriter export. "This is what makes a war-risk premium defensible, and it is the same file a prosecutor needs."
6. **Close.** "Three or four ships a day now sail where twenty used to, and every sailing is an insurance decision as much as a naval one. This is the file that decision rests on."

---

## 8. Retro-validation — do this, it is your strongest evidence

Build a labelled set of real 2023–2026 Black Sea incidents from open reporting: strikes on merchant vessels, mine contacts, known STS events, known dark-port calls. Replay the AIS and environmental data around each and record what the system would have surfaced, at what time, at what rank.

Even a handful of cases lets you say something no competing team can: *"On this date, our queue would have put this vessel first, this many minutes before the event, and here is the alert it would have raised."* Include at least one case where the system correctly stays quiet.

---

## 9. Real vs simulated — disclose plainly

- **Real:** AIS ingest and tracks, gap classification, geofences from published corridor and NAVTEX data, GNSS interference layer, sanctions and NACP matching, all scoring maths, the forensic packager, the UI, and the retro-validation.
- **Simulated:** the coastal EO/thermal feed and its geolocation accuracy; the declared transit manifest (reconstructed from public arrival data, not the real classified caravan plan); some vessel metadata; the fast-contact scenario.
- **Unavailable and stated as such:** satellite AIS, coastal radar, real manifest access, real air-defence status.

Put this on a slide. The challenge explicitly rewards honesty about limits, and in this domain overclaiming is also a safety problem.

---

## 10. Pitfalls

- **Sparse and hostile AIS.** Coverage in the northwestern Black Sea is patchy. Record a golden window on day one and build the demo so it runs from replay if the feed dies mid-pitch.
- **Everything looks spoofed.** Without the interference layer your false-positive rate is catastrophic. Wire it in early, not at hour 30.
- **Dark ≠ hostile, and here dark ≠ even unusual.** State the base rate loudly and design around it.
- **Absence of evidence.** Fog, night without thermal, sea state, and cloud over the Sentinel pass all mean "blind", not "clear". Compute a per-frame visibility metric and propagate it into confidence. A clean "no threats detected" from a blind sensor is the dangerous failure mode.
- **OPSEC.** Do not demo live positions of Ukrainian assets, real manifest data, or anything resembling air-defence coverage. Use historical and synthetic data for anything sensitive, and say why.
- **Legal geometry.** The corridor runs through Romanian and Bulgarian territorial waters, and the Turkish Straits regime applies at the exit. Enforcement authority differs in every segment. Your report should be usable by whoever *does* have jurisdiction, which is part of why there are four export shapes.
- **Resist ML anomaly detection.** Rule-based plus simple statistics is more explainable, more demo-safe, and far easier to defend in an evidence context.
- **PostGIS performance.** Pre-buffer geofences, spatial-index, downsample track points.

---

## 11. Human-in-the-loop and scope limits

State these in the deck; they are both ethically necessary and good product design.

- The tool **classifies and prioritises**. It does not engage, cue weapons, or generate firing solutions, and it has no interface to anything that does.
- Every recommendation names a *protective* action: warn, hold, re-route, cover, inspect, escort.
- The tool never asserts intent. Reports separate **observation** (what a sensor recorded), **inference** (what the algorithm computed, with uncertainty), and **hypothesis** (what it might mean).
- An explicit **abstain** class — "insufficient evidence, defer to the watch officer" — must exist and must fire visibly in the demo.
- Every dispatch decision is recorded with the operator's identity, reasoning, and timestamp. The machine recommends; the human decides; the log shows which was which.
- The AOI contains civilian merchant traffic, neutral-flag vessels, and crews of many nationalities. Misclassification has consequences that no confidence score compensates for. Design for restraint.

---

## 12. Metrics worth reporting

- **precision@5** on the dispatch queue, not global accuracy
- **alerts per operator-hour** — workload is the real bottleneck
- **median lead time** before contact reaches CPA with a protected vessel
- **calibration** (Brier / ECE) on the confidence output, with a reliability diagram
- **false-positive rate on manifested silent transits** — the Black Sea-specific metric, and the one that proves you understood the sea
- **asset-hours per prevented incident** versus a naive proximity-alert baseline

---

## 13. Stretch, in priority order

1. Sentinel-1 SAR cross-cue automated over the AOI on a schedule, not a single pre-fetched scene.
2. Mock coastal-radar track input for genuine three-way fusion.
3. Passive RF: a "radar on, AIS off" detector. A silent hull still radiates navigation radar, and that combination is a stronger non-cooperative signature than a camera blob at night or in fog. Receive-only, and check local regulation.
4. Per-hull pattern-of-life baselines and deviation scoring.
5. Convoy sequencing optimiser: given the queue, the threat picture, and available protection, propose a departure order for the caravan plan.
6. Underwriter-facing risk API — per-transit risk score with full provenance, aimed directly at the constraint that is actually keeping ships in port.

---

## 14. Path to fielding (put one slide on this)

- **Brave1** — Ukraine's defence tech cluster is the standard route to grant funding, testing, and introduction to end users.
- **End-user trials:** Ukrainian Navy, Maritime Guard of the State Border Guard Service, USPA.
- **Commercial parallel track:** war-risk underwriters and P&I clubs. They have budget, an immediate need, and no procurement cycle. This track can fund the defence track.
- **Interoperability target:** Delta, then EU MARSUR / NATO MARCOM for hazard and incident sharing.

---

## Appendix A: what changed from the Baltic plan

| Baltic version | Ukraine version |
|---|---|
| Cable and pipeline protection | Merchant shipping protection in a contested approach |
| Dark = suspicious | Dark = usually defensive; manifest is the cooperative source |
| Scarce asset = patrol boat, boarding team | Scarce asset = departure slot, escort, air-defence cover, warning |
| Spoof detection | Spoof-versus-ambient-jamming discrimination |
| Nordic open AIS feeds | aisstream + GFW + Sentinel-1, all degraded, plus NAVTEX |
| SAR as stretch goal | SAR as core, because AIS cannot be relied on |
| Evidence for prosecution | Evidence for insurers, IMO, sanctions, and prosecution — four exports |
| Cloud-deployed | Field profile runs offline on one box |
| — | Forensic incident mode |
| — | Drifting-mine and floating-object watch |
| — | Retro-validation against real 2023–2026 incidents |

## Appendix B: the five EDTH Hamburg challenges

1. **The Unjammable Drone at 50–100 km** — passive detection and defeat of fibre-optic FPV drones.
2. **Guarding the Maritime Approaches** — fuse EO + AIS for port/approach situational awareness; evidence-grade output. *(chosen, reframed to the Black Sea)*
3. **Countering a State Disinformation Campaign** — detect fabricated content, false claims, and coordinated amplification, fast.
4. **Protecting a Critical Site From Small Drones** — affordable layered detect-classify-alert for one fixed site.
5. **Last-Metre Defense** — terminal-layer defeat of a small drone with no working radio link.

Note that the Black Sea reframing keeps you squarely inside challenge #2's stated criteria — which vessel, on what track, with what confidence, and where the tool must defer to a human — while making the scenario current. Confirm with the organisers that a non-Baltic AOI is acceptable before you commit at hour zero.
