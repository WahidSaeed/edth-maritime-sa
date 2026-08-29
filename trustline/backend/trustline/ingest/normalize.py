"""Raw AIS -> AisMessage (§4.1). Accepts aisstream.io decoded JSON or a
Marine-Cadastre-shaped payload. Pure transformation, perception-free."""
from __future__ import annotations

from datetime import datetime, timezone

from ..models import AisMessage, VesselStatic

_LAT_SENTINEL, _LON_SENTINEL = 91.0, 181.0
_SOG_SENTINEL, _COG_SENTINEL, _HDG_SENTINEL = 102.3, 360.0, 511


def _f(v, sentinel=None):
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if sentinel is not None and abs(v - sentinel) < 1e-6:
        return None
    return v


def _int(v, sentinel=None):
    if v is None:
        return None
    try:
        v = int(float(v))
    except (TypeError, ValueError):
        return None
    return None if sentinel is not None and v == sentinel else v


def _dt(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


def normalize(raw: dict, *, received_at: datetime | None = None, source: str = "aisstream",
              msg_id: str | None = None) -> AisMessage | None:
    meta = raw.get("MetaData") or raw.get("metadata") or {}
    body = raw.get("Message") or raw.get("message") or raw
    for k in ("PositionReport", "StandardClassBPositionReport", "ShipStaticData",
              "ExtendedClassBPositionReport"):
        if k in body:
            body = body[k]
            break

    mmsi = raw.get("mmsi") or meta.get("MMSI") or body.get("UserID") or body.get("mmsi")
    if mmsi is None:
        return None
    mmsi = int(mmsi)
    msg_type = int(body.get("MessageID") or body.get("type") or raw.get("msg_type") or 0)
    rx = received_at or _dt(meta.get("time_utc")) or datetime.now(timezone.utc)

    lat = _f(body.get("Latitude") or body.get("lat") or body.get("y"), _LAT_SENTINEL)
    lon = _f(body.get("Longitude") or body.get("lon") or body.get("x"), _LON_SENTINEL)
    if lat is not None and not (-90 <= lat <= 90):
        lat = None
    if lon is not None and not (-180 <= lon <= 180):
        lon = None

    pa = body.get("PositionAccuracy")
    if pa is None:
        pa = body.get("position_accuracy") or body.get("accuracy")

    return AisMessage(
        received_at=rx, reported_at=_dt(meta.get("time_utc")), mmsi=mmsi,
        msg_type=msg_type or (1 if lat is not None else 5),
        lon=lon, lat=lat,
        sog_kn=_f(body.get("Sog") or body.get("sog") or body.get("speed"), _SOG_SENTINEL),
        cog_deg=_f(body.get("Cog") or body.get("cog") or body.get("course"), _COG_SENTINEL),
        heading_deg=_int(body.get("TrueHeading") or body.get("heading"), _HDG_SENTINEL),
        rot=_f(body.get("RateOfTurn") or body.get("rot")),
        nav_status=_int(body.get("NavigationalStatus") or body.get("status")),
        position_accuracy=bool(pa) if pa is not None else None,
        source=source, msg_id=msg_id, raw=raw,
    )


def static_from(raw: dict) -> VesselStatic | None:
    inline = raw.get("_static")
    if inline:
        mmsi = (raw.get("MetaData") or {}).get("MMSI")
        if mmsi is None:
            return None
        return VesselStatic(int(mmsi), imo=inline.get("imo"), name=inline.get("name"),
                            call_sign=inline.get("call_sign"), ship_type=inline.get("ship_type"),
                            dim_bow=_int(inline.get("length")), dim_stern=0,
                            dim_port=_int(inline.get("width")), dim_starboard=0)
    body = raw.get("Message", {}).get("ShipStaticData") or raw.get("ShipStaticData")
    if not body:
        return None
    dim = body.get("Dimension") or {}
    mmsi = raw.get("MetaData", {}).get("MMSI") or body.get("UserID")
    if mmsi is None:
        return None
    return VesselStatic(int(mmsi), imo=_int(body.get("ImoNumber")),
                        name=(body.get("Name") or "").strip() or None,
                        call_sign=(body.get("CallSign") or "").strip() or None,
                        ship_type=_int(body.get("Type")),
                        dim_bow=_int(dim.get("A")), dim_stern=_int(dim.get("B")),
                        dim_port=_int(dim.get("C")), dim_starboard=_int(dim.get("D")),
                        destination=(body.get("Destination") or "").strip() or None)
