"""The evidence weight table, and the family caps that keep it honest.

Build plan Section 4F. Every log-likelihood-ratio constant lives in
``evidence_weights.yaml`` next to this module rather than inline at its call
site, which buys two things the inline constants could not:

**A hash on every verdict.** :attr:`Weights.sha256` is stamped into every
ledger, evidence card and forensic package. A number quoted off this system
months later names the exact weight set that produced it, so a reviewer can
separate "the evidence changed" from "we retuned the weights". Nothing here is
learned; the hash exists to make the hand-set values auditable, not to version
a fitted model.

**Family caps.** Adding decibans assumes conditional independence between
terms. Several of ours are plainly correlated -- the three synthetic-track
fingerprints are three views of one track generator, and the ambient
interference field, the neighbourhood test and a transponder's self-reported
EPFS trouble are three readings of one regional denial. Correlated keys are
grouped into a family whose summed contribution is clamped to a cap *before*
it enters the posterior. Without the clamp the exculpatory side is the
dangerous one: three independent-looking discounts totalling -24 dB will talk
you out of a spoofer that is genuinely sitting inside a jammed cell.

Set ``MARITIME_EVIDENCE_WEIGHTS`` to an absolute path to score against a
different weight set; the hash changes with it, which is the point.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

import yaml

ENV_VAR = "MARITIME_EVIDENCE_WEIGHTS"
DEFAULT_PATH = Path(__file__).with_name("evidence_weights.yaml")

# Sections of the YAML that map a key straight to a deciban value.
_SCALAR_SECTIONS = ("incriminating", "exculpatory", "observation")


class UnknownWeightError(KeyError):
    """A term asked for a weight key that is not in the table.

    Raised rather than defaulted: a term scoring 0 dB because someone typo'd
    its key is a silent hole in the ledger, and the whole design rests on
    every term being separable and challengeable.
    """


@dataclass(frozen=True, slots=True)
class Family:
    """A set of correlated keys and the bound on their joint contribution."""

    name: str
    members: frozenset[str]
    cap: float
    why: str

    def clamp(self, raw_db: float) -> float:
        """Bound ``raw_db`` in the family's own direction.

        A positive cap bounds incrimination, a negative cap bounds
        exculpation. A family whose members happen to sum against its cap's
        sign is passed through untouched -- the cap is a ceiling on how much
        one underlying fact may be worth, not a floor.
        """

        if self.cap >= 0:
            return min(raw_db, self.cap)
        return max(raw_db, self.cap)


@dataclass(frozen=True, slots=True)
class FamilyContribution:
    """What one family contributed to a posterior, before and after the cap."""

    family: str
    keys: tuple[str, ...]
    raw_db: float
    applied_db: float
    cap: float
    why: str

    @property
    def clamped(self) -> bool:
        return abs(self.applied_db - self.raw_db) > 1e-9

    def to_dict(self) -> dict[str, Any]:
        return {
            "family": self.family,
            "keys": list(self.keys),
            "raw_db": round(self.raw_db, 2),
            "applied_db": round(self.applied_db, 2),
            "cap": self.cap,
            "clamped": self.clamped,
            "why": self.why,
        }


@dataclass(frozen=True, slots=True)
class Weights:
    version: str
    path: Path
    sha256: str
    prior: dict[str, float]
    scalars: dict[str, float]
    computed: dict[str, dict[str, float]]
    families: dict[str, Family]
    family_of: dict[str, str] = field(default_factory=dict)

    # -- lookup ------------------------------------------------------------

    @property
    def keys(self) -> frozenset[str]:
        """Every key the table defines, computed ones included."""

        return frozenset(self.scalars) | frozenset(self.computed)

    def db(self, key: str) -> float:
        """The deciban value for ``key``.

        Refuses keys under ``computed:``, whose magnitude comes from the data
        rather than from this file -- ask for :meth:`scale` instead.
        """

        try:
            return float(self.scalars[key])
        except KeyError:
            if key in self.computed:
                raise UnknownWeightError(
                    f"{key!r} is a computed term; its magnitude comes from the data. "
                    f"Use weights.scale({key!r}, ...) for its parameters."
                ) from None
            raise UnknownWeightError(f"no evidence weight named {key!r} in {self.path}") from None

    def scale(self, key: str, param: str) -> float:
        """One parameter of a computed term, e.g. ``scale("GAP_UNEXPLAINED", "cap")``."""

        try:
            return float(self.computed[key][param])
        except KeyError:
            raise UnknownWeightError(f"no computed parameter {key}.{param} in {self.path}") from None

    def family_for(self, key: str | None) -> Family | None:
        if key is None:
            return None
        name = self.family_of.get(key)
        return None if name is None else self.families[name]

    # -- scoring -----------------------------------------------------------

    def apply(self, terms: Iterable[tuple[str | None, float]]) -> tuple[float, list[FamilyContribution]]:
        """Sum ``(key, delta_db)`` pairs, clamping each family to its cap.

        Returns the total and one :class:`FamilyContribution` per family that
        had a member present, so the caller can render the clamp rather than
        silently applying it.
        """

        total = 0.0
        grouped: dict[str, list[tuple[str, float]]] = {}
        for key, delta_db in terms:
            fam = self.family_for(key)
            if fam is None:
                total += delta_db
            else:
                grouped.setdefault(fam.name, []).append((key or "", delta_db))

        contributions: list[FamilyContribution] = []
        for name in sorted(grouped):
            fam = self.families[name]
            members = grouped[name]
            raw = sum(d for _, d in members)
            applied = fam.clamp(raw)
            total += applied
            contributions.append(
                FamilyContribution(
                    family=name,
                    keys=tuple(k for k, _ in members),
                    raw_db=raw,
                    applied_db=applied,
                    cap=fam.cap,
                    why=fam.why,
                )
            )
        return total, contributions

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "weights_hash": self.sha256,
            "source": self.path.name,
            "families": {
                n: {"members": sorted(f.members), "cap": f.cap, "why": f.why}
                for n, f in sorted(self.families.items())
            },
        }


def _load(path: Path) -> Weights:
    raw_bytes = path.read_bytes()
    doc = yaml.safe_load(raw_bytes) or {}

    scalars: dict[str, float] = {}
    for section in _SCALAR_SECTIONS:
        for key, value in (doc.get(section) or {}).items():
            if key in scalars:
                raise ValueError(f"{path}: weight {key!r} defined twice")
            scalars[key] = float(value)

    computed = {k: dict(v or {}) for k, v in (doc.get("computed") or {}).items()}
    overlap = set(computed) & set(scalars)
    if overlap:
        raise ValueError(f"{path}: {sorted(overlap)} defined both as scalar and computed")

    families: dict[str, Family] = {}
    family_of: dict[str, str] = {}
    known = set(scalars) | set(computed)
    for name, spec in (doc.get("families") or {}).items():
        members = frozenset(spec.get("members") or ())
        unknown = members - known
        if unknown:
            raise ValueError(f"{path}: family {name!r} names undefined weights {sorted(unknown)}")
        for m in members:
            if m in family_of:
                raise ValueError(
                    f"{path}: {m!r} is in two families ({family_of[m]}, {name}); "
                    "a key belongs to at most one family or the caps compose unpredictably"
                )
            family_of[m] = name
        families[name] = Family(
            name=name,
            members=members,
            cap=float(spec["cap"]),
            why=" ".join((spec.get("why") or "").split()),
        )

    return Weights(
        version=str(doc.get("version", "unversioned")),
        path=path,
        sha256="sha256:" + hashlib.sha256(raw_bytes).hexdigest(),
        prior={k: float(v) for k, v in (doc.get("prior") or {}).items()},
        scalars=scalars,
        computed=computed,
        families=families,
        family_of=family_of,
    )


@lru_cache(maxsize=4)
def _cached(path: str) -> Weights:
    return _load(Path(path))


def weights() -> Weights:
    """The active weight table. Cached per path; honours ``MARITIME_EVIDENCE_WEIGHTS``."""

    return _cached(os.environ.get(ENV_VAR) or str(DEFAULT_PATH))


def db(key: str) -> float:
    """Shorthand for ``weights().db(key)`` -- the common call at a term site."""

    return weights().db(key)


def scale(key: str, param: str) -> float:
    return weights().scale(key, param)


def weights_hash() -> str:
    return weights().sha256
