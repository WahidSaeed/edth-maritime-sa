## The reason the two are separable at all

Jamming and spoofing degrade a track through different causal paths, and that asymmetry is what you exploit.

Denial acts on the **receiver**: the transponder loses lock, so it emits either no position, a frozen last-known position, or a wildly noisy one — and it *tells you it did*. AIS message 1/2/3 carries a UTC-second field where 61 means the EPFS is in manual mode, 62 dead reckoning, 63 inoperative, and 60 unavailable. It also carries a position-accuracy bit and a RAIM flag. Those fields are a first-party confession of GNSS trouble, and a spoofer has no reason to set them.

Spoofing acts on the **message content**: someone constructs a plausible-looking, high-precision, internally-consistent position report. Jamming physically cannot produce that. So the right structure is not "downweight everything inside the jammed region" — that hands the adversary perfect cover — but a causal table:

| Indicator | Jamming can cause it? |
|---|---|
| Frozen position, advancing timestamp | Yes |
| Position jump / teleport | Yes |
| Degraded accuracy flag, UTC-second 61–63 | Yes |
| Position on land, implausible SOG | Yes |
| Duplicate MMSI in two places | **No** |
| Invalid MMSI structure / bad IMO check digit | **No** |
| Name–flag–callsign churn | **No** |
| Declared dimensions vs observed hull size | **No** |
| Reported velocity contradicted by observed bearing rate | **No** |

Only the "Yes" rows get exculpated by the interference layer. The "No" rows are jamming-immune and stay at full weight even inside a denial zone. That single design choice is defensible in a report and kills the obvious attack on your own tool.

## The ambient field

Build I(x, t) as a spatiotemporal raster, roughly 0.25° cells at 15-minute steps, from four independent contributions:

- **ADS-B derived** (gpsjam-style): fraction of aircraft in the cell reporting NIC/NACp below threshold. This is the strong one — an adversary spoofing one hull's AIS cannot make overflying aircraft degrade. It is evidence they can't forge.
- **AIS self-reported**: rate of UTC-second ≥ 60 and position-accuracy-low among *all* receptions in the cell.
- **Behavioural**: fraction of tracks in the cell showing frozen or discontinuous positions.
- **Priors**: published emitter locations, historical Black Sea interference climatology.

Kernel-smooth or krige to get both a mean and a variance — you need the variance, because "we don't know the interference state here" is a different report line from "there was none."

## The neighbourhood test, stated properly

For contact *i*, take the N tracks within radius R and window T, and let k of them exhibit the same anomaly class. Under ambient denial, k/N should be high and roughly equal to the field estimate p_amb. Under isolated adversarial behaviour, k/N should sit at the background rate p_0.

Score it as a straight likelihood ratio in decibans:

```
LLR = 10·log10 [ Binom(k; N, p_0) / Binom(k; N, p_amb) ]
```

Positive means adversarial, negative means environment-attributed, and it lands directly in your §4F ledger with no new machinery. With N = 15, p_amb = 0.7, p_0 = 0.05: k = 14 gives roughly −16 dB (strongly exculpatory); k = 1 gives about +9 dB (incriminating). The demo moment you described — 14 degraded together vs 1 alone — is literally these two numbers.

If you want the more standard formulation for the write-up, this is a Local Moran's I on the anomaly residual: a High-High cluster is ambient, a High-Low spatial outlier is adversarial. The binomial version is easier to explain to a judge and easier to debug at hour 30.

Two things to get right or the test lies to you:
- **Neighbours must be independent of the suspect.** Exclude any track sharing the suspect's receiver path, or a coordinated multi-hull spoof looks ambient.
- **Match the anomaly class.** Comparing a frozen-position ship against neighbours with degraded-accuracy flags is comparing different failure modes.

## Bearing rate — the range-free killer

From a fixed camera at known position and heading:

```
θ_obs = θ_cam + atan((u − c_x) / f_x)
```

Predicted bearing rate from the vessel's own reported state:

```
dθ_pred/dt = SOG · sin(COG − θ) / r
```

You don't have *r* reliably, but you don't need it for the decisive cases. The sign and the shape carry the discrimination:

- A **frozen** spoof (or a jammed frozen position) predicts dθ_pred/dt ≈ 0 while you observe steady bearing drift.
- A **fabricated velocity** predicts a bearing sign flip at CPA at time t₁; you observe it at t₂. Cross-correlate the two bearing series (or DTW them) and the lag is your test statistic.
- Only if the observed track is consistent with *some* physically plausible (r, SOG, COG) triple does the vessel survive.

The precision is better than people expect. At 1920 px across a 40° HFOV, f_x ≈ 2640 px, so 2 px of centroid error is about 0.04°. Over a 60-second track that's a bearing-rate uncertainty well under a milliradian per second — far tighter than the discrepancy any fabricated velocity produces.

Crucially, a *jammed* ship usually passes this test on the kinematic half and fails only on absolute position: the hull is really there, really moving as observed, and its reported position is offset. That asymmetry — position wrong, motion right — is itself a signature of denial rather than deception.

## Synthetic-track fingerprints

These are cheap and pure statistics, so they're demo-safe:

- **Jitter autocorrelation.** Real GNSS position residuals are colored, with lag-1 autocorrelation typically 0.7–0.95 from ionospheric and multipath persistence. Simulators emit white noise (ρ₁ ≈ 0) or none at all (ρ₁ undefined, variance ≈ 0). Detrend against a fitted track and test ρ₁.
- **LSB quantisation.** AIS encodes position in 1/10000 minute. Real positions fill the least significant digits uniformly; generators often snap to round decimal degrees. Chi-square on the LSB histogram.
- **Too-perfect kinematics.** Reported SOG/COG vs SOG/COG derived by differencing consecutive positions. Real transponders show a small non-zero residual. A residual of *exactly* zero across many reports is as suspicious as a huge one — the simulator computed both from the same model.

## Where it lands

All of it collapses into ledger terms, which is the point:

```
duplicate MMSI, 40 nm apart, 90 s               +18 dB   (jam-immune)
bearing rate contradicts reported velocity      +12 dB   (jam-immune)
lag-1 jitter autocorrelation 0.02               +6 dB
neighbourhood: 1 of 15 tracks degraded          +9 dB
ambient interference field: low, ADS-B clean    −2 dB
```

versus the exculpated case, same top-level anomaly, opposite verdict:

```
position 2 nm off observed bearing              +8 dB
neighbourhood: 14 of 15 degraded               −16 dB
ADS-B NIC degraded over same cell               −6 dB
UTC-second field = 62 (dead reckoning)          −5 dB
identity checks all clean                       −4 dB
```

Two failure modes to name in the deck before a judge names them for you. First, an adversary operating *inside* a jamming footprint deliberately, which the causal table handles but only for the jam-immune indicators — say so out loud. Second, an actual coordinated multi-hull spoof, which reads as ambient by construction; the ADS-B cross-check is what breaks it, because faking aircraft degradation is a different and much harder operation.
