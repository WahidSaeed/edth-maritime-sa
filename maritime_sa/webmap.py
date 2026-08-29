"""Scene -> GeoJSON adapters for the Next.js / MapLibre frontend.

The build plan (Section 5) puts a "static frontend on Vercel" against this
API. ``api.py`` already serves the ranked queue and the evidence cards as
plain JSON; a map also needs *geometry* -- the declared corridor, the
geofenced zones, camera fields of view, the GNSS-denial footprint, and the
per-contact track history. These are all read-only projections of an
existing :class:`~maritime_sa.scene.Scene`; nothing here classifies,
decides, or adds an engagement surface (Section 11).

Everything is expressed as GeoJSON with a ``layer`` property so the client
can split one FeatureCollection into MapLibre layers. Coordinates are
``[lon, lat]`` (GeoJSON order), unlike the ``[lat, lon]`` used elsewhere in
the package.
"""

from __future__ import annotations

from typing import Any

from .geodesy import destination, m_to_nm, nm_to_m
from .geofence import LatLon
from .pipeline import WatchResult

_WEDGE_RANGE_NM = 8.0


def _pt(pos: LatLon) -> dict[str, Any]:
    return {"type": "Point", "coordinates": [pos.lon, pos.lat]}


def _feature(geometry: dict[str, Any], properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def _ring(polygon: tuple[LatLon, ...]) -> list[list[float]]:
    ring = [[p.lon, p.lat] for p in polygon]
    if ring and ring[0] != ring[-1]:
        ring.append(ring[0])
    return ring


def _bbox(features: list[dict[str, Any]]) -> list[float] | None:
    xs: list[float] = []
    ys: list[float] = []

    def walk(coords: Any) -> None:
        if not coords:
            return
        if isinstance(coords[0], (int, float)):
            xs.append(coords[0])
            ys.append(coords[1])
            return
        for c in coords:
            walk(c)

    for f in features:
        walk(f["geometry"]["coordinates"])
    if not xs:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]


def _camera_wedge(pos: LatLon, bearing_deg: float, hfov_deg: float, steps: int = 16) -> dict[str, Any]:
    start = bearing_deg - hfov_deg / 2.0
    end = bearing_deg + hfov_deg / 2.0
    arc = [
        destination(pos, start + (end - start) * i / steps, nm_to_m(_WEDGE_RANGE_NM))
        for i in range(steps + 1)
    ]
    ring = [[pos.lon, pos.lat]] + [[p.lon, p.lat] for p in arc] + [[pos.lon, pos.lat]]
    return {"type": "Polygon", "coordinates": [ring]}


def scene_geo(scene: Any) -> dict[str, Any]:
    """Static geometry for the AOI as one tagged FeatureCollection."""

    features: list[dict[str, Any]] = []

    for corr in scene.geofences.corridors:
        features.append(
            _feature(
                {"type": "LineString", "coordinates": [[p.lon, p.lat] for p in corr.centreline]},
                {
                    "layer": "corridor",
                    "corridor_id": corr.corridor_id,
                    "half_width_nm": corr.half_width_nm,
                    "name": "Declared transit corridor",
                },
            )
        )

    for z in scene.geofences.zones:
        features.append(
            _feature(
                {"type": "Polygon", "coordinates": [_ring(z.polygon)]},
                {
                    "layer": "zone",
                    "kind": z.kind.value,
                    "zone_id": z.zone_id,
                    "name": z.name,
                    "text": z.text,
                    "in_force_from": z.in_force_from,
                    "in_force_to": z.in_force_to,
                    "source": z.source,
                },
            )
        )

    for a in scene.protected_assets:
        features.append(
            _feature(
                _pt(a.pos),
                {
                    "layer": "protected_asset",
                    "asset_id": a.asset_id,
                    "kind": a.kind,
                    "name": a.name,
                    "crew": a.crew,
                    "laden": a.laden,
                },
            )
        )

    for cam in scene.cameras.values():
        features.append(
            _feature(
                _pt(cam.pos),
                {
                    "layer": "camera",
                    "camera_id": cam.camera_id,
                    "bearing_deg": cam.bearing_deg,
                    "hfov_deg": cam.hfov_deg,
                    "is_thermal": cam.is_thermal,
                },
            )
        )
        features.append(
            _feature(
                _camera_wedge(cam.pos, cam.bearing_deg, cam.hfov_deg),
                {"layer": "camera_fov", "camera_id": cam.camera_id, "is_thermal": cam.is_thermal},
            )
        )

    occupied = set(scene.occupied_ports)
    for name, (lat, lon) in scene.ports.items():
        if name in occupied:
            continue
        features.append(
            _feature(
                {"type": "Point", "coordinates": [lon, lat]},
                {"layer": "port", "name": name},
            )
        )

    for name, (lat, lon) in scene.occupied_ports.items():
        features.append(
            _feature(
                {"type": "Point", "coordinates": [lon, lat]},
                {"layer": "occupied_port", "name": name},
            )
        )

    fc: dict[str, Any] = {"type": "FeatureCollection", "features": features}
    bbox = _bbox(features)
    if bbox is not None:
        fc["bbox"] = bbox
    # focus_bbox is the working area the client fits to on load: the declared
    # corridors, the geofenced zones and the protected assets. It spans the
    # basin once the basin lanes are in, and still drops the lone camera
    # wedges and stray port markers that would otherwise pad the view.
    focus = _bbox(
        [f for f in features if f["properties"]["layer"] in ("corridor", "zone", "protected_asset")]
    )
    fc["properties"] = {"aoi": scene.aoi_name, "now": scene.now, "focus_bbox": focus or bbox}
    return fc


def track_geo(scene: Any, contact_id: str) -> dict[str, Any] | None:
    """One contact's track history: the polyline plus classified gap segments.

    The polyline carries a parallel ``times`` array -- one epoch second per
    coordinate, in the same order. GeoJSON has no per-vertex time, so the
    convention is a properties array of equal length, and it is what lets the
    console scrub a playhead along a track without asking the server for a
    new scene at every step (a scene rebuild is ~0.9 s; a client-side filter
    on this array is free).

    ``cogs`` and ``sources`` ride along for the same reason: the client needs
    to orient the ship icon at the playhead, and to tell a real AIS fix from
    an interpolated one, without a second round trip.
    """

    contact = scene.contact(contact_id)
    if contact is None or contact.track is None:
        return None
    tr = contact.track
    # 5 dp is ~1 m, well inside AIS position accuracy, and roughly halves the
    # payload for a window's worth of tracks -- this is display geometry, not
    # the geodesy the indicators run on.
    line = [[round(p.pos.lon, 5), round(p.pos.lat, 5)] for p in tr.points]
    times = [round(p.t, 1) for p in tr.points]
    features: list[dict[str, Any]] = [
        _feature(
            {"type": "LineString", "coordinates": line},
            {
                "layer": "track",
                "contact_id": contact_id,
                "mmsi": contact.mmsi,
                "name": contact.name,
                "n_points": len(tr.points),
                "times": times,
                "t_start": times[0] if times else None,
                "t_end": times[-1] if times else None,
                # heading to draw at the playhead: reported COG where the
                # transmitter gave one, else the course derived from the
                # track itself, which is the pair the spoof indicators
                # compare -- keep them distinguishable, do not coalesce.
                "cogs": [None if p.cog_deg is None else round(p.cog_deg, 1)
                         for p in tr.points],
                "derived_cogs": [None if p.derived_cog_deg is None else round(p.derived_cog_deg, 1)
                                 for p in tr.points],
                "sources": [p.source for p in tr.points],
            },
        )
    ]
    for g in tr.gaps:
        features.append(
            _feature(
                {
                    "type": "LineString",
                    "coordinates": [
                        [g.start_pos.lon, g.start_pos.lat],
                        [g.end_pos.lon, g.end_pos.lat],
                    ],
                },
                {
                    "layer": "track_gap",
                    "contact_id": contact_id,
                    "classification": g.classification.value,
                    "duration_s": round(g.duration_s, 1),
                    "implied_speed_kn": round(g.implied_speed_kn, 1),
                    "rationale": g.rationale,
                    # so a scrubbing client can reveal the gap at the moment
                    # it opened rather than showing every gap from t=0
                    "t_start": g.start_t,
                    "t_end": g.end_t,
                },
            )
        )
    return {"type": "FeatureCollection", "features": features}


def tracks_geo(scene: Any) -> dict[str, Any]:
    """Every contact's track in one FeatureCollection, timestamps included.

    The console's time scrubber needs all of them at once: with only the
    selected contact's track the playhead moves one ship and leaves the rest
    parked at the window's end, which reads as a bug. One window's worth of
    tracks is a few thousand coordinates -- far cheaper than the ~0.9 s scene
    rebuild that asking the server per scrub step would cost.
    """

    features: list[dict[str, Any]] = []
    for c in scene.contacts:
        if c.track is None:
            continue
        fc = track_geo(scene, c.contact_id)
        if fc is not None:
            features.extend(fc["features"])
    return {
        "type": "FeatureCollection",
        "features": features,
        "properties": {
            "now": scene.now,
            # the scrubbable extent of this window, so the client does not
            # have to scan every vertex to find its own bounds
            "t_start": min(
                (f["properties"]["t_start"] for f in features
                 if f["properties"]["layer"] == "track"
                 and f["properties"]["t_start"] is not None),
                default=None,
            ),
            "t_end": max(
                (f["properties"]["t_end"] for f in features
                 if f["properties"]["layer"] == "track"
                 and f["properties"]["t_end"] is not None),
                default=None,
            ),
        },
    }


def interference_field_geo(
    scene: Any, *, step_deg: float = 0.1, pad_deg: float = 0.2, t: float | None = None
) -> dict[str, Any]:
    """Sample the ambient GNSS interference field over the AOI as a grid.

    Emits a square cell per sample point with ``mean`` / ``variance`` /
    ``present`` / ``unknown`` so the client can shade a denial layer and tell
    "no denial here" apart from "we cannot say" (interference.py docstring).
    """

    when = scene.now if t is None else t
    lats = [p.lat for c in scene.contacts if (p := c.last_pos) is not None]
    lons = [p.lon for c in scene.contacts if (p := c.last_pos) is not None]
    if not lats:
        return {"type": "FeatureCollection", "features": []}
    lat0, lat1 = min(lats) - pad_deg, max(lats) + pad_deg
    lon0, lon1 = min(lons) - pad_deg, max(lons) + pad_deg

    features: list[dict[str, Any]] = []
    lat = lat0
    while lat <= lat1 + 1e-9:
        lon = lon0
        while lon <= lon1 + 1e-9:
            s = scene.interference.sample(lat + step_deg / 2, lon + step_deg / 2, when)
            # Only cells with a real interference signal. The blanket
            # "unknown" prior (mean 0.05, high variance) returned where there
            # is no data near a cell is not worth painting across the map;
            # the point probe (/interference) still reports it.
            if s.mean >= 0.2:
                features.append(
                    _feature(
                        {
                            "type": "Polygon",
                            "coordinates": [
                                [
                                    [lon, lat],
                                    [lon + step_deg, lat],
                                    [lon + step_deg, lat + step_deg],
                                    [lon, lat + step_deg],
                                    [lon, lat],
                                ]
                            ],
                        },
                        {
                            "layer": "interference",
                            "mean": round(s.mean, 3),
                            "variance": round(s.variance, 4),
                            "present": s.present,
                            "unknown": s.unknown,
                        },
                    )
                )
            lon += step_deg
        lat += step_deg
    return {"type": "FeatureCollection", "features": features, "properties": {"t": when}}


def watch_scene(result: WatchResult) -> dict[str, Any]:
    """Contacts joined to their queue verdict -- one call feeds the whole console."""

    pr = result.prioritisation
    by_id: dict[str, tuple[str, Any]] = {}
    for status, items in (
        ("queue", pr.queue),
        ("monitoring", pr.monitoring),
        ("suppressed", pr.suppressed),
    ):
        for q in items:
            by_id[q.contact_id] = (status, q)

    kinds_by_contact: dict[str, list[str]] = {}
    for ind in result.indicators:
        kinds_by_contact.setdefault(ind.contact_id, [])
        if ind.kind not in kinds_by_contact[ind.contact_id]:
            kinds_by_contact[ind.contact_id].append(ind.kind)

    contacts: list[dict[str, Any]] = []
    for c in result.scene.contacts:
        status, q = by_id.get(c.contact_id, ("none", None))
        contacts.append(
            {
                **c.to_dict(),
                "status": status,
                "queue": None if q is None else q.to_dict(),
                "indicator_kinds": kinds_by_contact.get(c.contact_id, []),
                "gnss": None
                if c.contact_id not in result.gnss
                else result.gnss[c.contact_id].to_dict(),
                "has_track": c.track is not None,
            }
        )

    return {
        "now": result.scene.now,
        "aoi": result.scene.aoi_name,
        "contacts": contacts,
        "queue": [q.to_dict() for q in pr.queue],
        "monitoring": [q.to_dict() for q in pr.monitoring],
        "suppressed": [q.to_dict() for q in pr.suppressed],
    }
