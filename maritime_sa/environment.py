"""Currents and wind -- needed to tell a drifting object from a propelled one.

Build plan Section 3.3 / 4D behaviour 3: a drifting mine or debris has a
"track velocity [that] matches the local current and wind vector, no wake,
tiny cross-section, no AIS". In the field this comes from Copernicus Marine
Service and Open-Meteo Marine; here it is a small analytic field with the
same query surface.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .geodesy import LatLon


@dataclass(frozen=True, slots=True)
class DriftVector:
    set_deg: float       # direction the water/air is moving *towards*, true
    rate_kn: float

    def components_kn(self) -> tuple[float, float]:
        r = math.radians(self.set_deg)
        return self.rate_kn * math.sin(r), self.rate_kn * math.cos(r)  # (east, north)


@dataclass(slots=True)
class EnvironmentField:
    """Uniform-ish current + wind with a gentle spatial gradient."""

    current: DriftVector = field(default_factory=lambda: DriftVector(set_deg=205.0, rate_kn=0.6))
    wind: DriftVector = field(default_factory=lambda: DriftVector(set_deg=225.0, rate_kn=12.0))
    wind_leeway_factor: float = 0.03   # fraction of wind speed imparted to a low-freeboard drifter

    def predicted_drift(self, pos: LatLon, t: float) -> DriftVector:
        """Expected velocity of an unpowered, low-freeboard object."""

        ce, cn = self.current.components_kn()
        we, wn = self.wind.components_kn()
        e = ce + self.wind_leeway_factor * we
        n = cn + self.wind_leeway_factor * wn
        rate = math.hypot(e, n)
        set_deg = (math.degrees(math.atan2(e, n)) + 360.0) % 360.0
        return DriftVector(set_deg=set_deg, rate_kn=rate)

    def is_consistent_with_drift(
        self, pos: LatLon, t: float, observed_sog_kn: float, observed_cog_deg: float,
        *, speed_tol_kn: float = 0.6, course_tol_deg: float = 35.0,
    ) -> bool:
        pred = self.predicted_drift(pos, t)
        if abs(observed_sog_kn - pred.rate_kn) > speed_tol_kn:
            return False
        d = abs(((observed_cog_deg - pred.set_deg) + 180.0) % 360.0 - 180.0)
        return d <= course_tol_deg
