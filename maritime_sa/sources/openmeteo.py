"""Currents and wind from Open-Meteo -- the drift-vs-propelled discriminator.

Build plan Section 3: "Currents and wind | Copernicus Marine Service (free),
Open-Meteo Marine | Needed to discriminate a drifting mine or debris from a
propelled contact." Open-Meteo needs no key and serves both a forecast/now
endpoint and a reanalysis archive, so this layer works identically for a
live window and a window from last March.

The one thing that must not be got wrong here is **convention**. The
:class:`~maritime_sa.environment.DriftVector` this feeds means "the direction
the water or air is moving *towards*". Open-Meteo reports:

* ``ocean_current_direction`` in oceanographic convention -- already the
  direction of travel, used as-is;
* ``wind_direction_10m`` in meteorological convention -- the direction the
  wind blows *from*, so it is rotated 180 degrees.

Getting that backwards would flip the predicted drift of a mine into the
opposite quadrant and turn a hazard broadcast into a missed threat, so it is
converted in one place and unit-tested.
"""

from __future__ import annotations

from datetime import datetime, timezone

from ..environment import DriftVector, EnvironmentField
from .base import SourceReport, SourceUnavailable, Window, http_get

SOURCE = "open-meteo"
MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

KMH_PER_KN = 1.852

# One representative point for the field. The AOI-wide gradient is small
# next to the discrimination tolerances in EnvironmentField (0.6 kn / 35 deg),
# so a basin-centre sample on the NW shelf -- where the drift vignettes
# actually play out -- is the honest resolution to claim.
SAMPLE_POINT = (45.9, 30.6)


def _to_towards(meteorological_deg: float) -> float:
    """Meteorological 'blowing from' -> 'moving towards'."""

    return (float(meteorological_deg) + 180.0) % 360.0


def _iso_day(t: float) -> str:
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d")


def _hour_index(times: list[str], target: float) -> int:
    """Index of the hourly sample nearest ``target`` epoch seconds."""

    best, best_d = 0, float("inf")
    for i, iso in enumerate(times):
        try:
            ts = datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
        d = abs(ts - target)
        if d < best_d:
            best, best_d = i, d
    return best


def _fetch_current(window: Window, lat: float, lon: float) -> tuple[float, float]:
    """(velocity_kn, set_deg) of the ocean current at the window's end."""

    if window.is_live:
        payload = http_get(
            SOURCE, MARINE_URL,
            params={"latitude": lat, "longitude": lon,
                    "current": "ocean_current_velocity,ocean_current_direction"},
        )
        cur = payload.get("current") or {}
        vel, direc = cur.get("ocean_current_velocity"), cur.get("ocean_current_direction")
    else:
        day = _iso_day(window.t1)
        payload = http_get(
            SOURCE, MARINE_URL,
            params={"latitude": lat, "longitude": lon,
                    "hourly": "ocean_current_velocity,ocean_current_direction",
                    "start_date": _iso_day(window.t0), "end_date": day},
            cache=True,
        )
        hourly = payload.get("hourly") or {}
        idx = _hour_index(hourly.get("time") or [], window.t1)
        vel = (hourly.get("ocean_current_velocity") or [None])[idx]
        direc = (hourly.get("ocean_current_direction") or [None])[idx]

    if vel is None or direc is None:
        raise SourceUnavailable(SOURCE, "no ocean-current coverage at the sample point")
    return float(vel) / KMH_PER_KN, float(direc)   # km/h -> kn, already 'towards'


def _fetch_wind(window: Window, lat: float, lon: float) -> tuple[float, float]:
    """(speed_kn, set_deg 'towards') of the 10 m wind at the window's end."""

    if window.is_live:
        payload = http_get(
            SOURCE, FORECAST_URL,
            params={"latitude": lat, "longitude": lon,
                    "current": "wind_speed_10m,wind_direction_10m", "wind_speed_unit": "kn"},
        )
        cur = payload.get("current") or {}
        spd, direc = cur.get("wind_speed_10m"), cur.get("wind_direction_10m")
    else:
        payload = http_get(
            SOURCE, ARCHIVE_URL,
            params={"latitude": lat, "longitude": lon,
                    "hourly": "wind_speed_10m,wind_direction_10m", "wind_speed_unit": "kn",
                    "start_date": _iso_day(window.t0), "end_date": _iso_day(window.t1)},
            cache=True,
        )
        hourly = payload.get("hourly") or {}
        idx = _hour_index(hourly.get("time") or [], window.t1)
        spd = (hourly.get("wind_speed_10m") or [None])[idx]
        direc = (hourly.get("wind_direction_10m") or [None])[idx]

    if spd is None or direc is None:
        raise SourceUnavailable(SOURCE, "no wind coverage at the sample point")
    return float(spd), _to_towards(direc)


def fetch(window: Window) -> tuple[EnvironmentField, SourceReport]:
    lat, lon = SAMPLE_POINT
    cur_kn, cur_set = _fetch_current(window, lat, lon)
    wind_kn, wind_set = _fetch_wind(window, lat, lon)

    field = EnvironmentField(
        current=DriftVector(set_deg=round(cur_set, 1), rate_kn=round(cur_kn, 2)),
        wind=DriftVector(set_deg=round(wind_set, 1), rate_kn=round(wind_kn, 1)),
    )
    pred = field.predicted_drift(None, window.t1)   # type: ignore[arg-type]
    return field, SourceReport(
        source=SOURCE,
        layer="environment",
        mode=window.mode,
        ok=True,
        detail=(
            f"at {lat},{lon}: current {cur_kn:.2f} kn -> {cur_set:.0f} deg, "
            f"wind {wind_kn:.1f} kn -> {wind_set:.0f} deg; "
            f"predicted drift {pred.rate_kn:.2f} kn -> {pred.set_deg:.0f} deg"
        ),
        records=2,
        endpoint=MARINE_URL if window.is_live else ARCHIVE_URL,
    )
