"""Bounded LLM adapter (§10): deterministic fallbacks work with the LLM disabled."""
from trustline.adapters.featherless import (
    FeatherlessAdapter,
    nl_query_fallback,
    template_explanation,
    validate_geofence,
)

NAVTEX = """
ZCZC
NAVWARN 214/26 BLACK SEA
FIRING EXERCISES
1. HAZARDOUS OPERATIONS IN AREA BOUNDED BY
   46-20N 030-50E, 46-20N 031-20E, 46-00N 031-20E, 46-00N 030-50E
NNNN
"""


def test_navtex_regex_fallback_parses_polygon():
    gf = FeatherlessAdapter(api_key=None).parse_navtex(NAVTEX)
    assert gf and gf.parsed_by == "regex-fallback" and gf.kind == "firing"
    assert len(gf.polygon) == 4 and validate_geofence(gf)


def test_geofence_outside_aoi_rejected():
    assert FeatherlessAdapter(api_key=None).parse_navtex(
        "AREA 10-00N 020-00W, 11-00N 020-00W, 10-00N 021-00W") is None


def test_template_explanation_mentions_limits_and_rejections():
    card = {"verdict": "ENV_DEGRADED", "headline": "Position unreliable.", "observability": "DEGRADED",
            "posterior_p": 0.2, "observations": [], "inferences": [{"summary": "14/31 peers degraded", "db": -12}],
            "considered_and_rejected": [{"key": "ISOLATED_ANOMALY", "why": "45% of peers affected"}],
            "limits": ["gpsjam data is 6 h old."]}
    txt = template_explanation(card)
    assert "6 h old" in txt and "45% of peers affected" in txt


def test_nl_query_is_whitelisted_not_sql():
    f = nl_query_fallback("vessels that went dark within 5 nm of the corridor in the last 6 hours")
    assert "within_nm_of_corridor" in f["fields"] and f["fields"]["window"]["value"] == 6
