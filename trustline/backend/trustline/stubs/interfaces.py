"""Stubbed interfaces (§9.5) — define, do not implement. Makes the boundary
visible in the architecture diagram; raises NotImplementedError."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime


class ThreatPrioritizer(ABC):
    """Rank non-TRUSTED verdicts against scarce interdiction assets. OUT OF SCOPE —
    this build ships an integrity layer, not a targeting system (§0.4)."""

    @abstractmethod
    def rank(self, verdicts: list, assets: list) -> list:
        raise NotImplementedError


class ForensicPackager(ABC):
    """Export a verdict + its full provenance chain in a court-admissible bundle."""

    @abstractmethod
    def package(self, mmsi: int, at: datetime) -> bytes:
        raise NotImplementedError


class ManifestSource(ABC):
    """Wire to a real USPA corridor-reporting feed. This build uses the synthetic
    transit_manifest table only (§1.2)."""

    @abstractmethod
    def declarations(self, at: datetime) -> list:
        raise NotImplementedError


class SarCrossCue(ABC):
    """Task a SAR satellite / asset against an unassociated visual contact."""

    @abstractmethod
    def cue(self, position: tuple[float, float], at: datetime) -> str:
        raise NotImplementedError
