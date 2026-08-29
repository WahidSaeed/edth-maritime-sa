"""The ambient GNSS interference field I(x, t).

Tech doc, "The ambient field": a spatiotemporal raster, ~0.25 deg cells at
15-minute steps, built from four independent contributions:

* ADS-B derived (gpsjam-style): fraction of aircraft in the cell reporting
  NIC/NACp below threshold. The strong one -- an adversary spoofing one
  hull's AIS cannot make overflying aircraft degrade.
* AIS self-reported: rate of UTC-second >= 60 and low position-accuracy
  among all receptions in the cell.
* Behavioural: fraction of tracks in the cell with frozen or discontinuous
  positions.
* Priors: published emitter locations, Black Sea interference climatology.

We keep a mean *and* a variance per cell, because "we don't know the
interference state here" is a different report line from "there was none."
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

CELL_DEG = 0.25
STEP_S = 15 * 60

# Weights for combining the four contributions into a single field value.
# ADS-B dominates because it is the hardest for an adversary to forge.
_W = {"adsb": 0.45, "ais_self": 0.25, "behavioural": 0.15, "prior": 0.15}


@dataclass(frozen=True, slots=True)
class InterferenceSample:
    mean: float          # 0..1 estimated fraction of positioning degraded
    variance: float      # estimator variance; high => "unknown", not "none"
    contributions: dict[str, float]

    @property
    def present(self) -> bool:
        """Is denial plausibly active here? Used to gate exculpatory terms."""

        return self.mean >= 0.35 and self.variance < 0.08

    @property
    def unknown(self) -> bool:
        return self.variance >= 0.08

    def to_dict(self) -> dict[str, Any]:
        return {
            "mean": round(self.mean, 3),
            "variance": round(self.variance, 4),
            "present": self.present,
            "unknown": self.unknown,
            "contributions": {k: round(v, 3) for k, v in self.contributions.items()},
        }


@dataclass(slots=True)
class CellObs:
    adsb_frac_low_nic: float | None = None
    adsb_aircraft_count: int = 0
    ais_frac_utc_ge60: float | None = None
    ais_reception_count: int = 0
    behavioural_frac_frozen: float | None = None
    prior_climatology: float = 0.05


def _key(lat: float, lon: float, t: float) -> tuple[int, int, int]:
    return (
        int(math.floor(lat / CELL_DEG)),
        int(math.floor(lon / CELL_DEG)),
        int(math.floor(t / STEP_S)),
    )


class InterferenceField:
    """Sparse raster with kernel smoothing over the observed cells."""

    def __init__(self) -> None:
        self._cells: dict[tuple[int, int, int], CellObs] = {}

    # -- ingest -------------------------------------------------------

    def observe(self, lat: float, lon: float, t: float, obs: CellObs) -> None:
        self._cells[_key(lat, lon, t)] = obs

    def add_adsb(self, lat: float, lon: float, t: float, frac_low_nic: float, aircraft: int) -> None:
        c = self._cells.setdefault(_key(lat, lon, t), CellObs())
        c.adsb_frac_low_nic = frac_low_nic
        c.adsb_aircraft_count = aircraft

    def add_ais_selfreport(self, lat: float, lon: float, t: float, frac_utc_ge60: float, n: int) -> None:
        c = self._cells.setdefault(_key(lat, lon, t), CellObs())
        c.ais_frac_utc_ge60 = frac_utc_ge60
        c.ais_reception_count = n

    def add_behavioural(self, lat: float, lon: float, t: float, frac_frozen: float) -> None:
        c = self._cells.setdefault(_key(lat, lon, t), CellObs())
        c.behavioural_frac_frozen = frac_frozen

    def add_prior(self, lat: float, lon: float, t: float, climatology: float) -> None:
        c = self._cells.setdefault(_key(lat, lon, t), CellObs())
        c.prior_climatology = climatology

    # -- query ------------------------------------------------------

    @staticmethod
    def _cell_value(obs: CellObs) -> tuple[float, float]:
        """Combine one cell's contributions -> (value, within-cell variance)."""

        parts: list[tuple[str, float, float]] = []  # (name, value, confidence 0..1)
        if obs.adsb_frac_low_nic is not None:
            conf = min(1.0, obs.adsb_aircraft_count / 8.0)
            parts.append(("adsb", obs.adsb_frac_low_nic, conf))
        if obs.ais_frac_utc_ge60 is not None:
            conf = min(1.0, obs.ais_reception_count / 20.0)
            parts.append(("ais_self", obs.ais_frac_utc_ge60, conf))
        if obs.behavioural_frac_frozen is not None:
            parts.append(("behavioural", obs.behavioural_frac_frozen, 0.6))
        parts.append(("prior", obs.prior_climatology, 0.3))

        wsum = 0.0
        vsum = 0.0
        contrib: dict[str, float] = {}
        for name, value, conf in parts:
            w = _W[name] * conf
            wsum += w
            vsum += w * value
            contrib[name] = value
        mean = vsum / wsum if wsum else obs.prior_climatology
        # variance falls as more high-confidence contributions agree
        agreement = np.var([v for _, v, _ in parts]) if len(parts) > 1 else 0.25
        coverage_penalty = max(0.0, 0.12 - 0.03 * len(parts))
        var = float(agreement * 0.5 + coverage_penalty)
        return mean, var

    def sample(self, lat: float, lon: float, t: float, *, kernel_cells: int = 1) -> InterferenceSample:
        """Kernel-smoothed estimate at a point, with an estimator variance."""

        ci = int(math.floor(lat / CELL_DEG))
        cj = int(math.floor(lon / CELL_DEG))
        ck = int(math.floor(t / STEP_S))
        num = den = 0.0
        var_acc = 0.0
        agg: dict[str, list[float]] = {}
        hits = 0
        for di in range(-kernel_cells, kernel_cells + 1):
            for dj in range(-kernel_cells, kernel_cells + 1):
                for dk in range(-1, 2):
                    obs = self._cells.get((ci + di, cj + dj, ck + dk))
                    if obs is None:
                        continue
                    hits += 1
                    dist2 = di * di + dj * dj + dk * dk
                    w = math.exp(-dist2 / 2.0)
                    mean, var = self._cell_value(obs)
                    num += w * mean
                    den += w
                    var_acc += w * var
                    for name, value in (
                        ("adsb", obs.adsb_frac_low_nic),
                        ("ais_self", obs.ais_frac_utc_ge60),
                        ("behavioural", obs.behavioural_frac_frozen),
                        ("prior", obs.prior_climatology),
                    ):
                        if value is not None:
                            agg.setdefault(name, []).append(value)
        if den == 0.0:
            # No data anywhere near: report the climatological prior with a
            # large variance so downstream reads it as "unknown".
            return InterferenceSample(0.05, 0.15, {"prior": 0.05})
        mean = num / den
        var = var_acc / den + (0.10 if hits < 3 else 0.0)
        contributions = {k: float(np.mean(v)) for k, v in agg.items()}
        return InterferenceSample(mean=min(1.0, mean), variance=var, contributions=contributions)

    def present_at(self, lat: float, lon: float, t: float) -> bool:
        return self.sample(lat, lon, t).present
