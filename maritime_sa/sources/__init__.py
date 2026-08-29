"""Real data connectors: one module per upstream, one shape per scene layer.

The seeded generator in :mod:`maritime_sa.scenario` builds the offline
scenario; this package builds the same :class:`~maritime_sa.scene.Scene`
layers out of live and archived public sources. Every connector takes a
:class:`~maritime_sa.sources.base.Window` and decides for itself whether that
window is live or historical.

============  ==========================  =================================
scene layer   live                        archive
============  ==========================  =================================
ais           ``aisstream`` (free key)    ``ais_store`` (recorded replay)
interference  ``adsb`` (no key)           ``gpsjam`` (no key)
environment   ``openmeteo`` (no key)      ``openmeteo`` (no key)
events        --                          ``gfw`` (free token)
manifest      ``manifest_file`` (operator-supplied; never derived from AIS)
eo            unavailable -- simulated in the seeded scenario only
============  ==========================  =================================

Two layers need no credentials at all, so ``build_live_scene`` produces a
real ambient-interference field and a real drift field out of the box; AIS
and the derived events light up when their free keys are present.

Nothing here is imported by the offline path. ``import maritime_sa.scenario``
still runs with no network, no keys, and no optional dependencies.
"""

from __future__ import annotations

from .base import (
    BLACK_SEA_BBOX,
    LIVE_HORIZON_S,
    Provenance,
    SourceReport,
    SourceUnavailable,
    Window,
    cache_dir,
)

__all__ = [
    "BLACK_SEA_BBOX",
    "LIVE_HORIZON_S",
    "Provenance",
    "SourceReport",
    "SourceUnavailable",
    "Window",
    "cache_dir",
]
