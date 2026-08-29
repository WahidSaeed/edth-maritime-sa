"""The declared transit manifest: the cooperative-track source.

Build plan Section 0, inversion 1: "A Baltic-style detector that scores
'dark = suspicious' would flag every friendly ship in the corridor and miss
the actual threat. The cooperative-track source cannot be AIS. It has to be
the declared transit manifest ... That manifest is your ground truth; AIS is
a noisy, partially-adversarial secondary."

So this is a first-class table, not a whitelist afterthought. In the real
system it is synthesised from USPA corridor reporting plus published
arrival/departure notices; here it is a plain in-memory store with the same
shape.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class DeclaredTransit:
    """One ship's declared passage through the corridor."""

    transit_id: str
    mmsi: int | None
    imo: int | None
    vessel_name: str
    flag: str | None
    declared_loa_m: float | None
    declared_beam_m: float | None
    origin_port: str
    dest_port: str
    etd: float                    # epoch seconds
    eta: float
    corridor_id: str
    cargo: str | None = None
    crew: int | None = None
    master_contactable: bool = True
    laden: bool | None = None     # consequence class: loaded vs ballast

    def active_at(self, t: float, *, slack_s: float = 6 * 3600) -> bool:
        return self.etd - slack_s <= t <= self.eta + slack_s


@dataclass(slots=True)
class ManifestMatch:
    transit: DeclaredTransit
    matched_on: str        # "mmsi" | "imo" | "name"
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "transit_id": self.transit.transit_id,
            "vessel_name": self.transit.vessel_name,
            "matched_on": self.matched_on,
            "confidence": self.confidence,
            "master_contactable": self.transit.master_contactable,
            "corridor_id": self.transit.corridor_id,
            "laden": self.transit.laden,
            "crew": self.transit.crew,
        }


def _norm_name(name: str) -> str:
    return "".join(c for c in name.upper() if c.isalnum())


class Manifest:
    """Lookup over declared transits, indexed for the pipeline's hot paths."""

    def __init__(self, transits: list[DeclaredTransit] | None = None) -> None:
        self._by_mmsi: dict[int, list[DeclaredTransit]] = {}
        self._by_imo: dict[int, list[DeclaredTransit]] = {}
        self._by_name: dict[str, list[DeclaredTransit]] = {}
        self._all: list[DeclaredTransit] = []
        for t in transits or []:
            self.add(t)

    def add(self, t: DeclaredTransit) -> None:
        self._all.append(t)
        if t.mmsi is not None:
            self._by_mmsi.setdefault(t.mmsi, []).append(t)
        if t.imo is not None:
            self._by_imo.setdefault(t.imo, []).append(t)
        self._by_name.setdefault(_norm_name(t.vessel_name), []).append(t)

    def __len__(self) -> int:
        return len(self._all)

    def all(self) -> list[DeclaredTransit]:
        return list(self._all)

    def active(self, t: float) -> list[DeclaredTransit]:
        return [d for d in self._all if d.active_at(t)]

    def match(
        self,
        *,
        mmsi: int | None = None,
        imo: int | None = None,
        name: str | None = None,
        at: float | None = None,
    ) -> ManifestMatch | None:
        """Best manifest match for a contact. MMSI > IMO > name."""

        def pick(cands: list[DeclaredTransit]) -> DeclaredTransit | None:
            if not cands:
                return None
            if at is None:
                return cands[0]
            act = [c for c in cands if c.active_at(at)]
            return (act or cands)[0]

        if mmsi is not None:
            hit = pick(self._by_mmsi.get(mmsi, []))
            if hit:
                return ManifestMatch(hit, "mmsi", 0.99)
        if imo is not None:
            hit = pick(self._by_imo.get(imo, []))
            if hit:
                return ManifestMatch(hit, "imo", 0.97)
        if name:
            hit = pick(self._by_name.get(_norm_name(name), []))
            if hit:
                return ManifestMatch(hit, "name", 0.7)
        return None

    def is_manifested(self, mmsi: int, at: float | None = None) -> bool:
        return self.match(mmsi=mmsi, at=at) is not None
