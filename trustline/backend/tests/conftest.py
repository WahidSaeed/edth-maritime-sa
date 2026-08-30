import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trustline.models import Fix, VesselStatic  # noqa: E402

T0 = datetime(2026, 7, 19, 12, 0, 0, tzinfo=timezone.utc)


def mk_fixes(coords, *, start=T0, step_s=10, sog=12.0, cog=90.0, heading=None, pa=None):
    return [Fix(t=start + timedelta(seconds=i * step_s), lon=lon, lat=lat, sog_kn=sog, cog_deg=cog,
                heading_deg=heading if heading is not None else cog, rot=0.0, nav_status=0,
                position_accuracy=pa, msg_id=f"ais_message:{i}")
            for i, (lon, lat) in enumerate(coords)]


@pytest.fixture
def cargo_static():
    return VesselStatic(mmsi=273123456, imo=9074729, name="TEST CARGO", ship_type=70,
                        dim_bow=100, dim_stern=100)
