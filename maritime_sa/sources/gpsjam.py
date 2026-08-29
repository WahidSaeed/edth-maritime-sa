"""Archived GNSS interference from ``gpsjam.org`` daily tiles.

Build plan Section 3: gpsjam is marked **critical** -- "without this layer
you will misclassify ambient jamming as adversarial spoofing." It publishes
one CSV per UTC day of H3 resolution-4 cells with ``count_good_aircraft`` /
``count_bad_aircraft``, derived from ADS-B integrity exactly the way
:mod:`maritime_sa.sources.adsb` does it live. That makes this the archive
half of the same layer, and the Black Sea climatology the seeded scenario
hard-codes becomes something we can actually pull for a given past day.

Two honest limits, both surfaced rather than smoothed over:

* **Daily resolution.** One value per cell per day, against the field's
  native 15-minute steps. We write the day's value across the window's steps
  and say so; it is a climatological prior for that day, not a time series.
* **H3 res-4 is coarser than the field's 0.25 deg cells** (~1770 km2 vs
  ~550 km2 at 45N, so roughly 3:1), and one H3 cell therefore paints several
  field cells. That widens the estimator variance rather than inventing
  detail, which is the behaviour the tech doc asks for.

Cell decoding needs the ``h3`` package (``pip install 'maritime-sa[live]'``);
without it this layer degrades and the live ADS-B path still works.
"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone

from ..interference import CELL_DEG, STEP_S, InterferenceField
from .base import SourceReport, SourceUnavailable, Window, http_get

SOURCE = "gpsjam"
ENDPOINT = "https://gpsjam.org/data/{day}-h3_4.csv"

# gpsjam's own reporting threshold: a cell is worth plotting once a handful
# of aircraft have been seen in it. Below this the fraction is noise.
_MIN_AIRCRAFT = 3


def _days(window: Window) -> list[str]:
    d0 = datetime.fromtimestamp(window.t0, tz=timezone.utc).date()
    d1 = datetime.fromtimestamp(window.t1, tz=timezone.utc).date()
    out, d = [], d0
    while d <= d1:
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _decode(hex_id: str) -> tuple[float, float] | None:
    import h3

    try:
        lat, lon = h3.cell_to_latlng(hex_id)
        return float(lat), float(lon)
    except Exception:
        return None


def fetch(window: Window, field: InterferenceField | None = None) -> tuple[InterferenceField, SourceReport]:
    """Pull each UTC day the window touches and paint it into the field."""

    try:
        import h3  # noqa: F401
    except ImportError as exc:
        raise SourceUnavailable(SOURCE, "h3 not installed (pip install 'maritime-sa[live]')") from exc

    field = field if field is not None else InterferenceField()
    days = _days(window)
    lat0, lon0, lat1, lon1 = window.bbox

    cells_written = 0
    days_ok: list[str] = []
    errors: list[str] = []
    degraded_cells = 0

    for day in days:
        url = ENDPOINT.format(day=day)
        try:
            # historical days never change -- cache them
            text = http_get(SOURCE, url, timeout=60.0, cache=True, as_text=True)
        except SourceUnavailable as exc:
            errors.append(f"{day}: {exc.reason}")
            continue

        # the day's steps, so the daily value covers the requested window
        day_start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
        steps = _steps(window, day_start)
        if not steps:
            continue

        in_aoi = 0
        for row in csv.DictReader(io.StringIO(text)):
            good = int(row.get("count_good_aircraft") or 0)
            bad = int(row.get("count_bad_aircraft") or 0)
            total = good + bad
            if total < _MIN_AIRCRAFT:
                continue
            ll = _decode(row["hex"])
            if ll is None:
                continue
            lat, lon = ll
            if not (lat0 <= lat <= lat1 and lon0 <= lon <= lon1):
                continue
            in_aoi += 1
            frac = bad / total
            if frac >= 0.35:
                degraded_cells += 1
            # paint every 0.25 deg field cell the H3 cell overlaps
            for flat, flon in _covered_cells(lat, lon):
                for t in steps:
                    # ADS-B contribution only. It is tempting to also write
                    # this in as that day's climatological prior, but the
                    # four contributions in InterferenceField are combined as
                    # *independent* evidence -- feeding one measurement into
                    # two of them would narrow the variance on the strength
                    # of a single observation.
                    field.add_adsb(flat, flon, t, frac_low_nic=frac, aircraft=total)
                    cells_written += 1
        if in_aoi:
            days_ok.append(day)

    if not days_ok:
        raise SourceUnavailable(
            SOURCE, "; ".join(errors) or f"no basin cells in {days[0]}..{days[-1]}"
        )

    return field, SourceReport(
        source=SOURCE,
        layer="interference",
        mode="archive",
        ok=True,
        detail=(
            f"{len(days_ok)}/{len(days)} day(s) ({days_ok[0]}..{days_ok[-1]}), "
            f"{degraded_cells} H3 cells above 35% bad-aircraft, "
            f"{cells_written} field-cell writes"
            + (f"; missing {len(errors)} day(s)" if errors else "")
        ),
        records=cells_written,
        endpoint=ENDPOINT.format(day="YYYY-MM-DD"),
    )


def _steps(window: Window, day_start: float) -> list[float]:
    """The field's 15-minute steps inside both the day and the window."""

    t = max(window.t0, day_start)
    end = min(window.t1, day_start + 86400)
    out = []
    t = (t // STEP_S) * STEP_S
    while t <= end:
        out.append(t)
        t += STEP_S
    return out


def _covered_cells(lat: float, lon: float) -> list[tuple[float, float]]:
    """The 0.25 deg field cells an H3 res-4 cell (~24 nm across) touches."""

    out = []
    for dlat in (-CELL_DEG, 0.0, CELL_DEG):
        for dlon in (-CELL_DEG, 0.0, CELL_DEG):
            out.append((lat + dlat, lon + dlon))
    return out
