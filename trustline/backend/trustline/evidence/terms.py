"""EvidenceTerm — the atomic unit of a verdict. Named, signed, sourced,
reproducible from `computed_from` (P2, P3, P5)."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..enums import EvidenceCategory

SUMMARY_TEMPLATES: dict[str, str] = {
    "POSITION_CHECK": "Position check: implausibility {score:.2f} (kinematic {a:.2f}, land {b:.2f}, self-consistency {c:.2f}, contradiction {d:.2f})",
    "GAP_UNEXPLAINED": "AIS silence of {duration_min:.0f} min with no benign explanation",
    "GAP_COVERAGE": "AIS silence explained by poor receiver coverage (p_reception={p_recv})",
    "GAP_SLOT_COLLISION": "AIS silence explained by VHF slot contention ({rho} vessels/10nm)",
    "GAP_DEFENSIVE_SILENCE_MANIFESTED": "Declared in the transit manifest and went quiet inside its own corridor — expected behaviour",
    "GAP_DEFENSIVE_SILENCE_INFERRED": "Commercial-normal vessel, quiet inside the corridor — consistent with defensive practice",
    "GAP_STATIONARY_MOORED": "AIS silence while moored/anchored; drift {drift_m:.0f} m",
    "GAP_TRANSMITTER_FAULT": "Recurrent silence pattern consistent with a faulty transmitter",
    "SUB_NOISE_JITTER": "Fix scatter sigma {sigma_m:.2f} m — below the GPS noise floor",
    "GRID_QUANTIZATION": "Coordinates quantized to a grid (chi2 p={chi2_p})",
    "CONSTANT_DELTA": "Inter-fix deltas suspiciously constant (CV={cv})",
    "CIRCLE_SIGNATURE": "Track fits a circle R2={r2}, radius {radius_nm} nm",
    "FROZEN_POSITION": "Position frozen across >={n_fixes} fixes while under way",
    "TELEPORT_WITH_COHERENCE": "Kinematically infeasible jump between two internally clean segments",
    "NATURAL_NOISE_SIGNATURE": "Elevated, unstructured scatter with GNSS-degradation markers — consistent with jamming",
    "NEIGHBORHOOD_REGIONAL": "{affected}/{peers} vessels within {radius_nm:.0f} nm show the same degradation",
    "ISOLATED_ANOMALY": "Anomaly isolated to this hull; {affected}/{peers} peers affected, interference low",
    "REGIONAL_INTERFERENCE_ACTIVE": "Regional GNSS interference active (index={index:.2f})",
    "CAMERA_CONTRADICTION": "Camera bearing rate contradicts broadcast course at z={z:.1f}",
    "DIMENSION_CONTRADICTION": "Declared LOA {declared_m:.0f} m vs observed ~{observed_m:.0f} m",
    "DUPLICATE_MMSI_SIMULTANEOUS": "Same MMSI reporting two positions {separation_km:.0f} km apart within {dt_min:.0f} min",
    "INVALID_MMSI_STRUCTURE": "MMSI structurally invalid: {reason}",
    "INVALID_IMO_CHECKSUM": "IMO number {imo} fails check-digit validation",
    "IDENTITY_CHURN_HIGH": "{changes} identity-field changes for this MMSI in the retention window",
    "IDENTITY_FULLY_VALID": "MMSI and IMO structurally valid; no identity churn",
    "PRIOR_CLEAN_HISTORY_30D": "No indicators fired for this MMSI in the prior 30 days",
}


@dataclass(frozen=True)
class EvidenceTerm:
    key: str
    db: float
    category: EvidenceCategory
    summary: str
    source_refs: tuple[str, ...] = ()
    computed_from: dict = field(default_factory=dict)

    @classmethod
    def make(cls, key: str, db: float, category: EvidenceCategory, *,
             source_refs: tuple[str, ...] = (), **computed: object) -> "EvidenceTerm":
        tmpl = SUMMARY_TEMPLATES.get(key, "{key}")
        try:
            summary = tmpl.format(key=key, **{k: ("?" if v is None else v) for k, v in computed.items()})
        except (KeyError, IndexError, ValueError, TypeError):
            summary = key
        return cls(key=key, db=round(float(db), 3), category=category, summary=summary,
                   source_refs=tuple(source_refs), computed_from=dict(computed))

    def to_dict(self) -> dict:
        return {"key": self.key, "db": self.db, "category": str(self.category),
                "summary": self.summary, "source_refs": list(self.source_refs),
                "computed_from": self.computed_from}


@dataclass(frozen=True)
class RejectedHypothesis:
    """A hypothesis considered and rejected — first-class (P3)."""
    key: str
    why: str

    def to_dict(self) -> dict:
        return {"key": self.key, "why": self.why}
