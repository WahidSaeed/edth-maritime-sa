"""Camera bearing-rate cross-check (§7). Trigonometry, not computer vision."""
from datetime import timedelta

from trustline.geo import destination
from trustline.models import Fix
from trustline.vision.bearing_rate import cross_check
from trustline.vision.geometry import CameraSite
from trustline.vision.synthetic import render_bearing_series
from tests.conftest import T0

CAM = CameraSite("CAM_ODESA_S", 46.42, 30.74, 42, 135, 55, 1920, 1080, 0.3)


def _track(cog_deg, sog_kn=12.0, n=30, step_s=10):
    start = destination(CAM.lonlat, 135.0, 12_000)   # ~12 km SE of the camera
    out = []
    p = start
    for i in range(n):
        out.append(Fix(t=T0 + timedelta(seconds=i * step_s), lon=p[0], lat=p[1],
                       sog_kn=sog_kn, cog_deg=cog_deg, heading_deg=cog_deg, rot=0.0))
        p = destination(p, cog_deg, sog_kn * 1852 / 3600 * step_s)
    return out


def test_matching_course_does_not_fire():
    tr = _track(60.0)
    obs = render_bearing_series(CAM, tr, seed=1)
    r = cross_check(CAM, obs, tr, association_conf=0.95, visibility=0.9)
    assert not r.fired


def test_fabricated_velocity_fires():
    tr = _track(60.0)
    # camera sees a very different bearing rate than the broadcast course implies
    obs = render_bearing_series(CAM, tr, seed=1, fabricate_rate_deg_s=0.25)
    r = cross_check(CAM, obs, tr, association_conf=0.95, visibility=0.9)
    assert r.fired and abs(r.z) > 4.0


def test_low_association_conf_never_accuses():
    tr = _track(60.0)
    obs = render_bearing_series(CAM, tr, seed=1, fabricate_rate_deg_s=0.25)
    r = cross_check(CAM, obs, tr, association_conf=0.5, visibility=0.9)
    assert not r.fired and "association" in r.reason


def test_blind_frame_never_fires():
    tr = _track(60.0)
    obs = render_bearing_series(CAM, tr, seed=1, fabricate_rate_deg_s=0.25)
    r = cross_check(CAM, obs, tr, association_conf=0.95, visibility=0.2)
    assert not r.fired
