# Maritime Situational Awareness — Competitive Landscape

Competitors for EDTH Hamburg #02 (Guarding the Maritime Approaches), grouped by where they play.
Verify specifics before quoting in a pitch — market moves fast (ownership, funding, product names).

## 1. Dark-vessel & anomaly analytics (closest competitors)

| Company | What they do | Notes |
|---|---|---|
| **Windward** (Israel, NASDAQ: WNW) | "Maritime AI" platform — behavioral risk scoring, dark activity, STS transfers, sanctions / deceptive shipping practices. | Market leader for exactly the "which vessel, what confidence" pitch. Sells to navies, coast guards, insurers, banks, commodity traders. |
| **Spire Maritime** (acquired exactEarth) | Satellite AIS + predictive analytics, vessel behavior, dark-ship detection. | Strong data backbone; analytics on top. |
| **Kpler** (acquired MarineTraffic + Spire's maritime data 2024-25) | Trade-flow intelligence, vessel tracking, compliance / dark-fleet monitoring. | Now owns MarineTraffic - huge distribution. |
| **Pole Star Global** (PurpleTrac) | Sanctions compliance, AIS-gap / spoofing detection, vessel screening. | Compliance-first buyer (banks, P&I clubs). |
| **Lloyd's List Intelligence** (Seasearcher) | Vessel risk, sanctions, dark activity, ownership. | Incumbent in maritime intel / insurance. |
| **Global Fishing Watch** (NGO, open) | IUU fishing detection, AIS-gap analysis. | Free; good reference implementation. |
| **Sinay**, **MarineTraffic enterprise API** | General maritime analytics. | |

## 2. Multi-sensor fusion / C2 platforms (systems integrators & primes)

| Company | Product |
|---|---|
| **Saab** | 9LV Combat Management System; coastal surveillance systems |
| **Thales** | DR BLUE, fixed & deployable Coastal Surveillance Systems, RECON MDA |
| **Leonardo** | Enterprise MDA / coastal radar + camera networks |
| **HENSOLDT** | Sensor fusion, coastal surveillance, Kelvin Hughes SharpEye radar |
| **Terma** (Denmark) | SCANTER radars + C-Series coastal surveillance C2 |
| **Airbus Defence and Space** | OceanFinder, maritime ISR, SAR + AIS fusion |
| **Kongsberg** | Coastal surveillance, naval C2 |
| **RTX (Raytheon), Lockheed Martin, L3Harris** | Wide-area MDA for navies |
| **Systematic** (SitaWare), **Peraton**, **SAIC** | C2 / MDA integration |

## 3. Space-based ISR feeding MDA (RF + SAR + EO)

- **HawkEye 360** — RF geolocation of vessels (including AIS-dark); dedicated MDA product.
- **Unseenlabs** (France) — RF detection of dark ships from satellite; direct analog to the "dark vessel" use case.
- **ICEYE**, **Capella Space**, **Umbra** — SAR imagery + ship detection; ICEYE offers a dark-vessel detection service.
- **Planet**, **Airbus (Pleiades)**, **Maxar** — EO tasking + automated ship detection.
- **Kayrros / Orbital Insight-type** geospatial analytics — vessel detection among other layers.
- **Kleos Space** — was RF maritime; ceased operations 2023.

## 4. Newer / defense-tech startups (peer group)

| Company | Angle |
|---|---|
| **Anduril** | Lattice for Maritime, Menace, Dive-LD. Lattice sensor-fusion C2 directly overlaps the "single coherent picture" ask. |
| **Saronic** (US) | Autonomous surface vessels incl. sensing / autonomy stack. |
| **Blackshark.ai** (Austria) | AI geospatial / synthetic environment + object detection for defense MDA. |
| **Helsing** (Germany) | Primarily ISR / EW / air; expanding to maritime (Lura acoustic, underwater). |
| **Tekever** (Portugal) | Maritime ISR drones + AI data platform; heavily used for EU border / maritime patrol. |
| **Ocean Infinity / Armada** | Robotic vessels + remote operations center. |
| **Orca AI**, **Avikus**, **Hefring Marine** | EO camera-based collision-avoidance / situational awareness - closest to the *camera* half, but commercial-shipping buyer, safety not threat/intent. |
| **Sea Machines**, **Marine AI (Guardian)** | Onboard autonomy + computer-vision situational awareness. |
| **Greenroom Robotics** (Australia, GAMA), **Scout Systems** | Maritime autonomy + MDA C2. |
| **Vatn Systems**, **HavocAI** | Low-cost autonomous vessels. |

## 5. Government / reference systems (the baseline, not buyers you compete with)

- **EMSA** — SafeSeaNet, Integrated Maritime Services / IMDatE, CleanSeaNet (SAR), and the EU **CISE** data-sharing framework.
- **EU FRONTEX** — EUROSUR fusion services (analytics provided by Airbus / CLS).
- **NATO** — Maritime Command MDA; CMRE (La Spezia) research.
- **US** — SeaVision (shared with partner nations), NMIO.
- **CLS (Collecte Localisation Satellites)** — runs much of the EU / Frontex vessel-detection analytics.

## 6. Open-source / DIY (what a hackathon judge will benchmark against)

- **Global Fishing Watch** models & datasets (open)
- **AIS-catcher**, **pyais**, **libais** — AIS decoding
- **Kystverket / DMA / Digitraffic / aisstream.io** — open AIS feeds
- **MovingPandas / Trackpy / GeoPandas** — trajectory analysis
- Academic **AIS anomaly detection** repos (mostly kinematic + LSTM)

## 7. Where a hackathon project can differentiate

Almost everyone above is either (a) a **data provider** with generic analytics, (b) a **prime** selling a EUR 10M+ integrated system, or (c) an **autonomy company** where MDA is a side effect. Under-served gaps:

- **Affordable, deployable EO-camera + AIS fusion for a single site** (one port, one wind farm, one cable landing). Windward / Kpler don't touch the camera; primes are too expensive; Orca AI does cameras but for collision avoidance, not threat / intent.
- **Evidence-grade, decomposable output** aimed at a watch officer's boarding decision - most tools give a risk score, not a defensible report with per-indicator provenance and confidence.

That is the wedge to pitch.
