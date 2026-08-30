"""APP-6D symbology for a contact.

What matters here: the SIDC is structurally a 20-digit APP-6D code, the
standard-identity digit carries the assessment and never claims HOSTILE, the
sea-surface entity code matches the vessel class, and the amplifier fields are
filled from AIS.
"""

from __future__ import annotations

from maritime_sa import app6
from maritime_sa.ais import VesselClass
from maritime_sa.pipeline import run_watch
from maritime_sa.scenario import build_watch_scene


def _result():
    b = build_watch_scene()
    return run_watch(b.scene, b.feed)


def test_sidc_is_twenty_digits_with_the_sea_surface_symbol_set():
    r = _result()
    for c in r.scene.contacts:
        s = app6.sidc(c)
        assert len(s) == 20 and s.isdigit()
        assert s[:3] == "100"          # version 10, context 0 (reality)
        assert s[4:6] == "30"          # symbol set: sea surface
        assert s[16:] == "0000"


def test_standard_identity_never_asserts_hostile():
    r = _result()
    for c in r.scene.contacts:
        for queued in (False, True):
            assert app6.standard_identity(c, queued) in {
                app6.PENDING,
                app6.UNKNOWN,
                app6.NEUTRAL,
                app6.SUSPECT,
            }


def test_queued_contact_reads_as_suspect_cooperative_as_neutral():
    r = _result()
    queued_ids = {q.contact_id for q in r.prioritisation.queue}
    assert queued_ids, "expected at least one queued contact in the seeded scene"
    for c in r.scene.contacts:
        if c.contact_id in queued_ids and not app6._is_fused(c):
            assert app6.standard_identity(c, True) == app6.SUSPECT
        elif c.is_cooperative and not app6._is_fused(c):
            assert app6.standard_identity(c, False) == app6.NEUTRAL


def test_entity_code_tracks_the_vessel_class():
    r = _result()
    for c in r.scene.contacts:
        if app6._is_fused(c):
            continue
        code = app6.sidc(c)[10:16]
        expected = app6._ENTITY.get(c.vessel_class, ("000000", ""))[0]
        assert code == expected


def test_cargo_hull_is_a_civilian_merchant_cargo_symbol():
    r = _result()
    c = r.scene.contact("AIS-271000999")
    assert c is not None and c.vessel_class is VesselClass.CARGO
    assert app6.sidc(c)[10:16] == "140101"


def test_amplifiers_carry_the_ais_identity_and_kinematics():
    r = _result()
    c = r.scene.contact("AIS-271000999")
    fields = {a["field"]: a["value"] for a in app6.amplifiers(c)}
    assert "T" in fields and c.name in fields["T"]
    assert "271000999" in fields["T1"]
    assert fields["Z"].endswith("kn")
    assert "V" in fields


def test_symbol_svg_is_well_formed_and_theme_neutral():
    r = _result()
    svg = app6.symbol_svg(r.scene.contact("AIS-271000999"))
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
    assert "viewBox" in svg


def test_describe_bundles_everything_the_console_needs():
    r = _result()
    d = app6.describe(r.scene.contact("AIS-271000999"), queued=True)
    assert set(d) >= {
        "sidc",
        "designator",
        "standard_identity",
        "entity_code",
        "amplifiers",
        "svg",
    }
    assert d["standard_identity"] == "SUSPECT"
