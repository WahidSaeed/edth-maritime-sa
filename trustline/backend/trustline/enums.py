"""Verdict / classification enums. Mirror in frontend."""
from __future__ import annotations

from enum import StrEnum


class GapClass(StrEnum):
    COVERAGE = "COVERAGE"
    SLOT_COLLISION = "SLOT_COLLISION"
    DEFENSIVE_SILENCE = "DEFENSIVE_SILENCE"
    STATIONARY_MOORED = "STATIONARY_MOORED"
    TRANSMITTER_FAULT = "TRANSMITTER_FAULT"
    UNEXPLAINED = "UNEXPLAINED"          # the ONLY class that adds positive LLR


class Verdict(StrEnum):
    TRUSTED = "TRUSTED"
    ENV_DEGRADED = "ENV_DEGRADED"                # not the vessel's fault
    IDENTITY_ANOMALY = "IDENTITY_ANOMALY"        # who it claims to be is wrong
    POSITION_FABRICATED = "POSITION_FABRICATED"  # what it claims to be doing is wrong
    ABSTAIN = "ABSTAIN"                          # MUST be reachable


class Observability(StrEnum):
    FULL = "FULL"
    DEGRADED = "DEGRADED"
    BLIND = "BLIND"


class NeighborhoodClass(StrEnum):
    REGIONAL = "REGIONAL"
    ISOLATED = "ISOLATED"
    AMBIGUOUS = "AMBIGUOUS"
    INSUFFICIENT_PEERS = "INSUFFICIENT_PEERS"


class CharacterClass(StrEnum):
    NATURAL = "NATURAL"
    SYNTHETIC = "SYNTHETIC"
    NEUTRAL = "NEUTRAL"


class EvidenceCategory(StrEnum):
    OBSERVATION = "OBSERVATION"
    INFERENCE = "INFERENCE"
    HYPOTHESIS = "HYPOTHESIS"
