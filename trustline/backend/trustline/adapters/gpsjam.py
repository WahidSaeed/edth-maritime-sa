"""gpsjam.org GNSS interference layer (§2.5.2).

Daily h3-indexed aggregates derived from ADS-B — independent of maritime data,
which is what makes it evidence rather than circular reasoning. Fetch the daily
file for the golden window on day one and COMMIT it.

Stub: the current gpsjam.org site moved to a SvelteKit build whose data endpoint
needs re-discovery. Until then, load a committed daily slice fixture; if none,
return an empty layer (callers route missing cells to ABSTAIN, P4).
"""
from __future__ import annotations

from datetime import datetime

from .base import Adapter, network_mode
from ..environment.interference import InterferenceLayer


class GpsjamAdapter(Adapter):
    name = "gpsjam"

    def daily_layer(self, day: datetime) -> InterferenceLayer:
        key = day.strftime("%Y-%m-%d")
        layer = InterferenceLayer()
        try:
            cells = self.load_fixture(key)
        except Exception:
            return layer  # empty -> confidence 0 -> ABSTAIN
        for c in cells.get("cells", []):
            layer.ingest((c["lon"], c["lat"]), day, float(c["index"]), "gpsjam",
                         sample_count=int(c.get("sample_count", 1)))
        return layer

    def available(self) -> bool:
        return network_mode() != "offline"
