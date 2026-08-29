"""Maritime Situational Awareness for the Greater Odesa approaches.

EDTH Hamburg challenge #02, reframed from the Baltic cable case to the
Ukrainian maritime corridor. See ``maritime-sa-build-plan.md`` and
``maritime-sa-tech.md`` for the reasoning this package implements.

Design constraints carried straight from the plan:

* Dark is not suspicious here. The cooperative-track source is the declared
  transit :mod:`~maritime_sa.manifest`, not AIS.
* Every score is an accumulation of separable log-likelihood ratios in
  decibans (:mod:`~maritime_sa.ledger`), each pointing back to a raw record,
  with an explicit home for exculpatory evidence.
* Rule-based plus simple statistics only. No ML anomaly detection: it is
  harder to defend in an evidence context (build plan Section 10).
* The tool classifies and prioritises. It never engages, cues weapons or
  asserts intent (build plan Section 11).
"""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__"]
