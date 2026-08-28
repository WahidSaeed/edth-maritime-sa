# Data Sources — Maritime SA, Black Sea AOI

**Status:** reviewed and endpoint-tested on 28 August 2026
**Owner:** Loc
**Context:** the build plan was written for the German Bight. Moving the AOI to the Black Sea invalidates part of it. Everything below was verified against the live endpoint, not taken from the plan.

---

## TL;DR

- **8 sources confirmed**, 6 conditional or pending access, **7 dropped**.
- Only **one** free live AIS source remains for our AOI: `aisstream.io`. Single point of failure, coverage undocumented. **Test it first.**
- **Sentinel-1 SAR moves from stretch goal to core.** It is the one sensor that still works when AIS is off or GPS is jammed.
- **EMODnet is out for this AOI.** Verified: 258 pipeline features in the North Sea, 0 in the Black Sea.
- **Two blockers that affect the build plan itself:** the interference layer has no external source (§10), and retro-validation has no historical Black Sea AIS (see the box at the end).
- **Sections 1 to 8 tell us where the ships are. Sections 9 to 14 are what makes this a Ukraine build** — incident ground truth, jamming, occupied ports. Without those we cannot show that a single alert matches reality.

---

## How to read this: two kinds of trust

Every verdict below separates two questions that are easy to conflate.

1. **Is the source trustworthy?** Is the provider legitimate, are the numbers real, is the licence clean? For almost everything here the answer is yes.
2. **Do the data transfer to our problem?** Do they describe the thing we actually have to detect? Here the answer is frequently **no**, and that is the real risk.

Sentinel-1 is a perfect example: an ESA-operated, calibrated, scientifically validated instrument that **cannot resolve the object our headline threat case is about**. Trustworthy source, wrong problem. Wherever that gap exists it is stated explicitly, because it belongs on the disclosure slide rather than in a post-mortem.

---

## Confirmed — we use these

### 1. aisstream.io — live AIS

**Why we take it:** after dropping the Nordic feeds it is the only free live AIS source that covers our AOI at all. Free API key, WebSocket, no infrastructure on our side.

**Endpoint:** `wss://stream.aisstream.io/v0/stream`

**Subscription message:**
```json
{
  "APIKey": "<KEY>",
  "BoundingBoxes": [[[43.0, 28.0], [47.0, 34.0]]],
  "FilterMessageTypes": ["PositionReport"]
}
```

**What comes back:**
```json
{
  "MessageType": "PositionReport",
  "MetaData": { "MMSI": 368207620, "ShipName": "EXAMPLE VESSEL", "Latitude": 25.76, "Longitude": -80.19 },
  "Message": { "PositionReport": {
    "UserID": 368207620, "Sog": 12.4, "Cog": 86.7, "TrueHeading": 87,
    "NavigationalStatus": 1, "RateOfTurn": 1, "Latitude": 25.76, "Longitude": -80.19
  }}
}
```

**Documented limits:**
- 3 subscribed connections per account, 3 open connections per IP
- must send the subscription within 3 seconds of connecting
- 1 subscription update per second per connection
- max 200 MMSI filters per subscription
- **messages are dropped if we do not read continuously** — the consumer must never block

**Risk (open):** coverage is aggregated from third-party shore stations, roughly 200 km range each. There is **no published coverage statement** for Romania, Bulgaria, Türkiye or Odesa. Unverified until we test.

---

### 2. Golden window recording — demo fallback

**Why we take it:** with no second live source there is no fallback. If the feed dies on stage, the demo dies with it.

**What we do:** record 3 hours of real traffic over the AOI on day one, store as line-delimited JSON, and build a replay player that feeds the same pipeline. The replay scrubber in the plan gets this for free.

**Non-negotiable.** This is stage insurance, not a nice-to-have.

---

### 3. Sentinel-1 SAR via Copernicus — dark vessel cross-cue

**Why we take it, and why it is promoted from stretch to core:** SAR sees through cloud, at night, and regardless of whether a vessel broadcasts AIS. In a sea with heavy GPS jamming and vessels going dark for self-protection, it is the only independent check we have. It is also the single most credible thing we can show a defence jury.

**Endpoint (metadata, no login required):**
```
https://catalogue.dataspace.copernicus.eu/odata/v1/Products?$filter=Collection/Name eq 'SENTINEL-1' and OData.CSC.Intersects(area=geography'SRID=4326;POINT(30.7 45.4)') and ContentDate/Start gt 2026-08-18T00:00:00.000Z&$top=6&$orderby=ContentDate/Start desc
```

**Verified result:** 6 scenes over the Danube delta, most recent `2026-08-28T15:43`, product `S1D_IW_GRDH_1SDV_20260828T154345`. HTTP 200, metadata served without authentication. Downloading the actual product needs a free account.

**Use `GRDH`** (ground-range detected, high res) for detection. `SLC` and `RAW` are heavier and we do not need them.

**Physical limits — these are hard, not tuning problems:**

| Constraint | Consequence for us |
|---|---|
| ~10 m pixel spacing, ~20 m effective resolution (IW GRDH) | A tanker is an obvious blob. **A 6 m attack USV is smaller than a single pixel.** |
| Sea clutter rises with wind and sea state | Small targets vanish exactly when the weather is bad, which is when they are most likely to be used |
| Platforms, buoys, wind turbines, azimuth ambiguities | Produce false targets that must be masked against a known-structure layer |
| Hours from acquisition to available product | Useless for any case where minutes matter |
| Revisit every few days per point | A snapshot, never a feed |

**The contradiction this creates in the build plan, and it needs resolving:** §3.2 sells SAR as "the honest answer to a sea where everyone is dark", while §4.D.1 names the small, fast, low-freeboard contact as the top threat case. **SAR does not see that object.**

Resolve it by splitting the claim cleanly:

- **SAR answers the shadow-fleet case** — large hulls, no AIS, offshore, hours-to-days timescale. It is genuinely strong here.
- **Camera plus fusion answers the attack case** — small, fast, near-shore, minutes timescale. SAR contributes nothing.

Say both out loud in the pitch. A juror who knows radar will otherwise dismantle the claim in one sentence.

---

### 3b. Sentinel-2 optical — supporting evidence only

Same provider, same trust level as Sentinel-1. Practically much weaker for us: **daylight only, cloud-blocked, ~5-day revisit.** The Black Sea is frequently overcast and **attacks come at night**. Useful to confirm that two large hulls lay alongside each other during a suspected transfer. Not useful for anything time-critical.

Planet and Umbra are commercial. A trial key may or may not arrive. Build nothing that depends on one.

### 4. OpenSanctions — shadow fleet and sanctions matching

**Why we take it:** more relevant in the Black Sea than it ever was in the North Sea. Concealed Crimea port calls, flag hopping and shadow-fleet tankers are the core problem in this theatre, not an edge case.

**Endpoint:**
```
https://data.opensanctions.org/datasets/latest/sanctions/targets.simple.csv
```
(follow redirects — the URL 307s)

**Verified:** 291,526 entities in the consolidated dataset. Roughly 1,970 vessel records in the first 60k rows alone.

**Real records pulled from the file:**
```
id=NK-223BSVnvKHYB96adihNXXZ  name=ABRAU            IMO9422964  listed 2026-07-24  EU-MARE
id=NK-24cf2zYe7LEKhr2zFck73j  name=Nurkez           flags: lr;pa;ru
id=NK-26vR5ddcEn7cQ7WaGBi3Po  name=Fuga Bluemarine  flags: gm;ru
```

Note the flag lists. `lr;pa;ru` is Liberia, Panama, Russia on one hull — **flag hopping is directly visible in the data**, we do not have to infer it. That is a ready-made indicator.

**Join key:** IMO number from the `identifiers` column, MMSI where present.

---

### 5. OpenStreetMap / Natural Earth — coastline and land mask

**Why we take it:** the position-on-land check matters far more here than in the North Sea. Under heavy GPS jamming, reported positions get pushed inland — that is a detector, not a nuisance.

**Natural Earth** for the coastline polygons (10m physical), **OSM via Overpass** if we need harbour and port polygons.

Free, global, no key, no rate concerns at our volume.

---

### 6. YOLO via ultralytics — vessel detection in imagery

**Why we take it:** off the shelf, runs immediately, no training needed for a first pass. Nothing about our IP lives here, so we spend no time on it.

---

## Conditional — take with an explicit caveat

### 7. Synthetic camera render (replaces real webcam footage)

**Why:** Ukrainian port webcams are shut down for security reasons; public camera feeds were used for targeting. The ports we care about publish nothing. *(Based on reporting — worth one confirmation before we state it on stage.)*

**Why this is fine:** we render the camera view from AIS positions and inject a dark contact. Full control of the scenario, we can inject a USV, and this is the component we already disclose as simulated. Honesty here is rewarded by the challenge brief.

### 8. Detector training data — all reachable, none of them about our problem

All four datasets below are legitimate, cleanly collected research data. The issue is not quality, it is **subject matter**. Checked individually:

| Dataset | What it actually contains | Fit for us |
|---|---|---|
| Singapore Maritime Dataset | Video from Singapore waters, daylight, calm harbour water, shore and on-board views | Fine for "there is a vessel" |
| SeaShips | ~7k images from Chinese coastal surveillance cameras, large vessels, daylight, fixed cameras | Fine for "there is a vessel" |
| **SeaDronesSee** | **Aerial imagery shot downward from a UAV, built for search and rescue of people in the water** | **Wrong viewpoint.** We look outward from shore toward the horizon, not down from above. Do not budget training time before someone opens it. |
| MaSTr1325 / MODD | Camera mounted **on a boat**, obstacle avoidance for unmanned surface vessels, small objects near the waterline | Closest of the four, still the wrong bearing |
| xView3 | SAR dark-vessel competition set. Labels derived by AIS matching, so **the ground truth is itself inferred and partly wrong**. Built for illegal fishing, not military traffic. Multi-TB. | Use published baselines only. Do not attempt to train on it in 48 h. |

**What none of them contain:** night, meaningful sea state, thermal imagery, a war zone, or a sea drone.

**Why that matters concretely:** a model trained on sunny harbour photographs degrades badly on a noisy night thermal frame in a swell. That is the best-documented failure mode in computer vision, not an edge case.

**The thermal row in the plan is the weakest line in it.** Open maritime thermal datasets barely exist, and the stated fallback is to synthesise our own. Training on self-generated imagery and then reporting accuracy on it only proves the model recognises our own renders. That is not dishonest as long as we say so — but we have to say so.

**Disclosure sentence, ready to use:**

> "Our detector is trained on daylight harbour imagery. No open dataset exists for sea drones at night, so we cannot claim performance on the case we care most about. That is the first data gap a real operator would have to close, and we can tell you exactly which data they would need."

That reads as a team that has built something before. Claiming the model detects everything reads as a team that has never tested one.

---

## Dropped — and why

| Source | Reason |
|---|---|
| Kystverket (NO) | North Sea and Barents Sea only. Zero records in our AOI. TCP stream on :5631 also returned no data in 8 s. |
| DMA (DK) | Baltic only. Additionally the data server `web.ais.dk` did not respond at all; only the DMA information page is up. |
| Digitraffic (FI) | Baltic only. Technically the cleanest of the three (HTTP 200, 161 features returned, needs `Digitraffic-User` and gzip headers) — but the wrong sea. |
| Harbour webcams (YouTube, windy.com) | Ukrainian port cams are down for security reasons. |
| **EMODnet Human Activities** | **Verified empty for our AOI.** See below. |

### EMODnet — the finding that changed

Initially rated "thin coverage". Testing shows it is not thin, it is **zero**.

```
emodnet:pipelines  total features            3951
emodnet:pipelines  bbox North Sea             258   <- control, filter works
emodnet:pipelines  bbox Black Sea NW            0
emodnet:windfarmspoly bbox Black Sea NW         0
```

The control query proves the bbox filter works, so the 0 is real, not a broken request. The layer names explain why — they are national contributions: `bshcontiscables` (DE), `pcablesnve` (NO), `rijkscables` (NL), `shomcables` (FR), `ukfibrecables`, `maltacables`. **No Romanian, Bulgarian, Turkish or Ukrainian contributor exists.**

**Replacement (to verify):** OSM via Overpass carries submarine pipelines and some cables as ways. The KAFOS cable system and the TurkStream / Blue Stream pipelines are the relevant Black Sea assets. Not yet tested.

---

## Requested, not yet available

### Global Fishing Watch

**Why we want it:** free API serving AIS **plus ready-made vessel detections derived from SAR imagery**. If granted, it removes roughly half of our Sentinel-1 processing work.

**Status:** `https://gateway.api.globalfishingwatch.org/v3/` returns **401**, token required. Registration submitted — approval has lead time, which is why it went out on day zero.

---

## Ukraine-specific layers

Everything above answers *where is which vessel*. None of it answers *what is actually happening in this war*. Without incident ground truth we cannot validate a single alert, and the jury will ask.

### 9. ACLED — incident ground truth

**Why we take it:** the only free source that gives us **attacks on shipping with coordinates and dates**. That is our validation set: replay our detector over a week where a strike is known to have happened and show what it flagged. Without it, every alert we produce is unfalsifiable.

**Verified:** the site and API documentation are up (HTTP 200). Note the **old endpoint `api.acleddata.com` is dead** (connection refused) — most tutorials online still reference it.

**Current access:**
```
Base URL   https://acleddata.com/api/
Auth       POST https://acleddata.com/oauth/token  ->  Authorization: Bearer <token>
Token life 24 h access token, 14 d refresh token
Register   myACLED account required before any API access
Limits     5,000 rows per request by default, pagination available
```

**Example call:**
```
https://acleddata.com/api/acled/read?_format=csv&country=Ukraine&event_date=2026-07-01|2026-08-28&event_date_where=BETWEEN&limit=3000
```

**Status:** registration required, not yet granted. Same lead-time problem as Global Fishing Watch, so it goes out on day zero.

**Caveat:** ACLED records conflict events, not maritime incidents specifically. Attacks on vessels in port and near-shore strikes will be in there; an incident 21 nm offshore may not be. Treat it as partial ground truth and cross-check against press reporting for the offshore cases.

### 10. GNSS jamming — we derive it ourselves, no external source

**The external option failed.** `gpsjam.org` is up but publishes **no downloadable data and no API**. Its numbers are derived from ADS-B Exchange aircraft reports, which is a paid feed and aviation data, not maritime. Do not plan a feature around it.

**Better answer, and it is our own IP:** derive the jamming layer from the AIS stream we already consume. If many distinct vessels in the same area simultaneously report impossible jumps, identical positions, or positions inland, that area is being jammed. That is a spatial cluster over our own data.

**Why this is strong for the pitch:** it turns a data gap into a detector nobody else has, it needs no key and no external dependency, and it directly addresses the problem that the AIS picture in this theatre is unreliable. It also protects us from the failure mode where we accuse an honest captain of spoofing when they are simply being jammed.

**Implementation note:** cluster by H3 cell or a simple grid, count distinct MMSI showing kinematic violations per cell per time window, threshold. Rule-based, explainable, demo-safe — consistent with the "resist ML" line in the build plan.

### 11. Occupied-port reference list — we build it

**Why we need it:** the indicator *"vessel concealed a call at an occupied port"* cannot exist without a list of those ports with coordinates. No open dataset ships this, so it is a small hand-built table. Thirty minutes of work, and it enables one of the strongest sanctions indicators we have.

**Starting set (coordinates approximate, verify before use):**
```
Sevastopol    44.62 N  33.53 E    Crimea
Kerch         45.35 N  36.47 E    Crimea, Kerch Strait
Feodosia      45.03 N  35.38 E    Crimea, oil terminal
Yalta         44.49 N  34.16 E    Crimea
Mariupol      47.09 N  37.55 E    Sea of Azov, occupied
Berdiansk     46.75 N  36.79 E    Sea of Azov, occupied
```

**How it is used:** buffer each port, then flag any vessel whose AIS track has a gap that begins and ends within plausible transit range of that buffer. That is the concealed-port-call indicator, and it pairs directly with the OpenSanctions flag-hopping data in section 4.

### 12. Copernicus EMS — port damage mapping

**Status:** service reachable (HTTP 200). Provides satellite-derived damage assessments for activated events.

**Why conditional:** activations are sporadic and event-driven, so we cannot count on coverage for a specific port on a specific day. Useful as supporting material for the pitch narrative, not as a live layer. Check whether an activation exists for Odesa or the Danube ports before spending time on it.

### Dropped in this pass

| Source | Reason |
|---|---|
| Ukrainian Sea Ports Authority (`uspa.gov.ua`) | HTTP 503 from our network. `port.gov.ua` does not respond at all. Not usable as a programmatic source. |
| `gpsjam.org` | Site is up but exposes no data file and no API; guessed daily-file URLs return 404. Underlying feed is paid aviation data. Superseded by section 10. |

---

## Added in the second pass — verified against the revised build plan

### 13. NGA navigational warnings — corridor, mine areas, restricted zones

**Best find of the audit.** The build plan asked us to "parse NAVTEX text into geofences". We do not have to source that ourselves — the US National Geospatial-Intelligence Agency serves it as **free, keyless JSON**.

```
https://msi.nga.mil/api/publications/broadcast-warn?status=active&output=json
```

**Verified:** HTTP 200, 386 active warnings, 206 kB. Seven touch the Black Sea or mine hazards. Real records from the call:

```
[A-682/2024]  BLACK SEA. UKRAINE. UKRAINIAN COASTAL WARNING COORDINATOR HAS DECLARED
              COASTAL APPROACH INSTRUCTIONS FOR ENTRY OR DEPARTURE IN UKRAINIAN PORTS
              0200Z TO 1700Z DAILY UNTIL FURTHER NOTICE ...

[A-2452/2023] BLACK SEA. UKRAINE. MINING OPERATIONS IN PROGRESS ... AREAS BOUND BY:
              46-22.50N 030-45.10E, 46-20.20N 030-53.10E, 46-11.90N 030-47.10E, ...

[A-2017/2023] BLACK SEA. ROMANIA. MINES REPORTED WITHIN FIVE MILES OF
              45-07.10N 030-09.70E.
```

**Why it matters twice over:**
1. Mine danger areas arrive as **ready-made coordinate polygons**. Regex the `DD-MM.MMN DDD-MM.MME` pattern and you have geofences in an afternoon.
2. `A-682/2024` is effectively part of the official corridor declaration — it gives us the transit geometry and the daily 0200Z–1700Z window. That **partially recovers what we lost when USPA blocked us**. It does not give us the ship list, only the corridor and the timing.

**Fields:** `msgYear, msgNumber, navArea, subregion, text, status, issueDate, authority, cancelDate`.

**Cross-check:** Turkish Kıyı Emniyeti (`kiyiemniyeti.gov.tr`) is reachable and publishes NAVTEX for the same area.

### 14. Open-Meteo Marine — current and wind

**Why we take it:** the build plan wants to tell a drifting mine from a propelled contact. That comparison needs the local current and wind vector. Free, no key, instant.

```
https://marine-api.open-meteo.com/v1/marine?latitude=45.4&longitude=30.7&hourly=wave_height,ocean_current_velocity,ocean_current_direction
```

**Verified live values for our AOI:** 0.96 m wave height, current 0.5 km/h from 180°.

**Rule it enables:** track velocity ≈ current + wind drift, no wake, no AIS, tiny cross-section → drifting object, hazard warning, **not** a threat alert. Copernicus Marine Service is the higher-fidelity fallback if we need it.

### Also verified reachable

| Source | Use |
|---|---|
| BlackSeaNews | Long-running open-source record of calls at occupied ports. Manual reference, no API. |
| KSE Institute | Shadow-fleet and price-cap datasets for prior-risk weighting by hull. |
| xView3 | Purpose-built SAR dark-vessel dataset and baselines. Adapt, do not train from scratch. |
| NOAA Marine Cadastre | Historical AIS in the right *format*, wrong sea. Algorithm development only. |
| OpenSeaMap | Takes over from EMODnet for ports, anchorages and seamarks. |
| SeaDronesSee | Reachable, **but check the viewpoint** — it is aerial search-and-rescue imagery shot downward from a UAV, not a shore camera looking at the horizon. MODD/MaSTr1325 is the closer match. |

### Also dropped in this pass

| Source | Reason |
|---|---|
| NACP "War & Sanctions" (`sanctions.nazk.gov.ua`) | Does not connect from our network — same pattern as USPA. Both Ukrainian government sources are unreachable for us. Worth one try from another network, but keep it off the critical path. OpenSanctions already covers EU/UK/US designations. |

---

## ⚠ Open feasibility risk: retro-validation has no historical AIS

The build plan calls retro-validation "your strongest evidence" and wants to replay incidents from 2023 to 2026. **We do not have historical Black Sea AIS to replay.**

1. `aisstream.io` is live-only. No history, at all.
2. DMA and NOAA are the wrong sea — the plan concedes this itself, and the DMA data server did not respond at all.
3. **GFW is the only candidate**, access is still pending, and whether it serves historical raw positions for this region is unverified.

**Consequence if GFW does not come through:** retro-validation can only cover incidents inside our own recording window, meaning from hour zero onward. That is a materially weaker claim than the plan assumes.

**Decide early:** chase GFW hard, buy a commercial historical extract, or rescope the section into a forward-looking validation plan and say so on the slide.

---

## Open actions

1. **Run the aisstream.io coverage test.** Bounding box `[[43.0, 28.0], [47.0, 34.0]]`, record 30 minutes, count distinct MMSI. **Under 50 vessels the live demo is not viable** and we move the AOI west to Constanța and the Danube delta.
2. Record the 3-hour golden window as soon as data is confirmed flowing.
3. Chase the Global Fishing Watch token.
4. Test OSM/Overpass as the EMODnet replacement for Black Sea infrastructure.
5. Confirm the Ukrainian webcam shutdown from a primary source before it goes on a slide.
6. **Register for ACLED** on day zero, same reasoning as Global Fishing Watch.
7. Build the occupied-port table (section 11) and verify the coordinates.
8. Prototype the AIS-derived jamming detector (section 10) — it needs no external access, so it can be built while we wait for tokens.
9. **Wire the NGA warnings API first among the geofence work** (section 13). It is free, keyless, and hands us the mine areas as polygons — the cheapest real capability on this list.
10. **Resolve the historical-AIS question** (box above). It decides whether the retro-validation section survives.

---

## Appendix — test log, 28 August 2026

```
aisstream.io                     200   service up, coverage undocumented
EMODnet WFS GetCapabilities      200   458 kB, 14 cable/pipeline/windfarm layers
EMODnet GetFeature (control)     200   258 pipelines North Sea / 0 Black Sea
OpenSanctions dataset index      200   291,526 entities
OpenSanctions targets CSV        200   ~1,970 vessels in first 60k rows
Natural Earth                    200
Copernicus OData query           200   6 Sentinel-1 scenes, newest 2026-08-28T15:43
AISHub                           200   requires contributing our own receiver — not feasible in 48 h
Global Fishing Watch API         401   auth required, registration pending
Digitraffic (FI)                 200   161 features, needs Digitraffic-User + gzip headers
ACLED site + API docs            200   OAuth bearer, base https://acleddata.com/api/
ACLED legacy api.acleddata.com   ---   dead, connection refused
gpsjam.org                       200   site only; /data/<date>-h3_4.json -> 404, no API
Ukrainian Sea Ports Authority    503   blocked from our network
port.gov.ua                      ---   no response
Copernicus EMS                   200   activation-based, not a live layer
NGA broadcast-warn API           200   386 active warnings, 7 Black Sea / mine related
Open-Meteo Marine                200   live wave + current for the AOI, no key
Turkish Kiyi Emniyeti            200   NAVTEX cross-check
BlackSeaNews / KSE Institute     200   manual reference sources
xView3 / SeaDronesSee            200   datasets reachable
NOAA Marine Cadastre             200   right format, wrong sea
OpenSeaMap                       200   replaces EMODnet for ports and seamarks
NACP sanctions.nazk.gov.ua       ---   no connection, same as USPA
DMA data server (web.ais.dk)     ---   no response; info page separately 200
Kystverket NMEA :5631            ---   no data within 8 s
```

All codes are a snapshot of that moment. Re-check before the build starts.
