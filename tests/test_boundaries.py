"""The invariants in CLAUDE.md, as tests rather than prose.

Four of this system's design rules are the kind that a reasonable, well-meant
change quietly breaks, and that no functional test would catch:

* **no ML in any decision path** -- the whole claim is that every score is a
  sum of hand-set, separable log-likelihood ratios. One `sklearn` import in a
  detector and the claim is gone, with nothing failing;
* **no outbound network outside `sources/`** -- the offline seeded scenario is
  what makes the demo reproducible with no key and no connectivity, and it
  stops being true the moment scoring code fetches something;
* **an accusation must show what it ruled out** -- serialising a one-sided
  case should fail loudly at the point it is written, not be noticed later by
  a reader; and
* **every weight key resolves** -- a typo'd key that silently scored 0 dB
  would be a hole in the ledger with no symptom.

The first two are checked by walking the AST rather than importing, so a
module that would fail on import still gets inspected.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

from maritime_sa.forensic import ForensicPackage
from maritime_sa.ledger import EmptyEvidenceError, EvidenceLedger
from maritime_sa.weights import weights

PKG = pathlib.Path(__file__).resolve().parents[1] / "maritime_sa"
SOURCES = PKG / "sources"

# Anything that opens a socket. `fastapi`/`uvicorn` are deliberately absent:
# api.py serves, it does not fetch.
NETWORK_MODULES = {
    "urllib.request",
    "urllib3",
    "requests",
    "httpx",
    "websockets",
    "aiohttp",
    "socket",
    "http.client",
    "ftplib",
    "telnetlib",
}

# Anything that fits or infers a model. The build plan's first constraint.
ML_MODULES = {
    "sklearn",
    "scikit_learn",
    "torch",
    "tensorflow",
    "keras",
    "xgboost",
    "lightgbm",
    "catboost",
    "ultralytics",
    "transformers",
    "statsmodels",
    "openai",
    "anthropic",
}


def _python_files() -> list[pathlib.Path]:
    return sorted(p for p in PKG.rglob("*.py") if "__pycache__" not in p.parts)


def _imported_modules(path: pathlib.Path) -> set[str]:
    """Top-level module names imported by ``path``, from the AST alone."""

    mods: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            mods.add(node.module)
    return mods


def _matches(module: str, banned: set[str]) -> str | None:
    """``httpx.AsyncClient`` matches ``httpx``; ``httpxfoo`` does not."""

    for b in banned:
        if module == b or module.startswith(b + "."):
            return b
    return None


@pytest.mark.parametrize("path", _python_files(), ids=lambda p: str(p.relative_to(PKG)))
def test_no_ml_anywhere_in_the_package(path: pathlib.Path) -> None:
    """No ML, no fitted models, no inference calls. Rule-based and simple
    statistics only -- including in ``sources/``, which is allowed to reach the
    network but not to think."""

    for module in _imported_modules(path):
        hit = _matches(module, ML_MODULES)
        assert hit is None, (
            f"{path.relative_to(PKG)} imports {module!r}. Every score in this system is a "
            "sum of hand-set separable LLRs; a fitted model in the decision path breaks the "
            "claim that each term is individually challengeable."
        )


@pytest.mark.parametrize("path", _python_files(), ids=lambda p: str(p.relative_to(PKG)))
def test_no_outbound_network_outside_sources(path: pathlib.Path) -> None:
    """Only ``maritime_sa/sources/`` may reach the network.

    That boundary is what lets the seeded scenario, the scoring pipeline and
    the whole test suite run with no key and no connectivity.
    """

    if SOURCES in path.parents:
        return
    for module in _imported_modules(path):
        hit = _matches(module, NETWORK_MODULES)
        assert hit is None, (
            f"{path.relative_to(PKG)} imports {module!r}, but only maritime_sa/sources/ may "
            "reach the network. Move the fetch into a connector that returns "
            "(data, SourceReport) or raises SourceUnavailable."
        )


def test_ingest_is_the_only_thing_that_touches_the_network() -> None:
    """The converse: the boundary is real, not vacuously satisfied."""

    reachers = {
        p.relative_to(PKG).as_posix()
        for p in _python_files()
        if any(_matches(m, NETWORK_MODULES) for m in _imported_modules(p))
    }
    assert reachers, "no module imports a network library; the boundary test would pass vacuously"
    assert all(r.startswith("sources/") for r in reachers), sorted(reachers)


# --------------------------------------------------------------------------
# Schema enforcement: an accusation owes an account of what it ruled out
# --------------------------------------------------------------------------

def test_ledger_that_accuses_without_rejecting_anything_refuses_to_serialise() -> None:
    led = EvidenceLedger(contact_id="C1")
    led.incriminating("unexplained AIS silence (90 min)", 7.0, key="GAP_UNEXPLAINED")

    with pytest.raises(EmptyEvidenceError, match="considered-and-rejected"):
        led.to_dict()

    led.reject(
        "the silence was a receiver-coverage hole",
        "P(poor coverage) 0.08 and 4% of nearby tracks silent in the same window",
    )
    assert led.to_dict()["considered_and_rejected"]


def test_ledger_that_accuses_nothing_owes_nothing() -> None:
    """A benign contact is not required to invent alternatives it never faced."""

    led = EvidenceLedger(contact_id="C2")
    led.exculpatory("declared transit ODE-114", -8.0, key="MANIFEST_TRANSIT_DECLARED")
    assert led.to_dict()["considered_and_rejected"] == []


def _package(**over):
    kw = dict(
        incident=_incident(),
        generated_t=0.0,
        aoi="test",
        victim_track=None,
        nearby_contacts=[],
        camera_stills=[],
        gnss_interference={},
        navtex_in_force=[],
        sentinel1=[],
        indicator_timeline=[],
        evidence_ledger=None,
        contra_evidence=[],
        considered_and_rejected=[{"hypothesis": "h", "rejected_because": "b", "provenance": {}}],
        limits=["EO is simulated in this build."],
        raw_evidence_hashes={},
    )
    kw.update(over)
    return ForensicPackage(**kw)


def _incident():
    from maritime_sa.forensic import Incident, IncidentType
    from maritime_sa.geodesy import LatLon

    return Incident(
        incident_id="INC-TEST",
        kind=list(IncidentType)[0],
        t=0.0,
        pos=LatLon(46.0, 30.7),
        victim_mmsi=None,
        victim_name="TEST",
        narrative="test",
    )


def test_forensic_package_needs_limits() -> None:
    with pytest.raises(EmptyEvidenceError, match="states no limits"):
        _package(limits=[]).to_dict()


def test_forensic_package_needs_contra_evidence_or_a_rejected_hypothesis() -> None:
    with pytest.raises(EmptyEvidenceError, match="contra-evidence"):
        _package(contra_evidence=[], considered_and_rejected=[]).to_dict()


def test_forensic_package_is_signable_when_both_are_present() -> None:
    pkg = _package().sign()
    assert pkg.verify()
    assert pkg.to_dict()["weights_hash"].startswith("sha256:")


# --------------------------------------------------------------------------
# Weight table integrity
# --------------------------------------------------------------------------

def _referenced_keys() -> set[str]:
    """Every weight key named in the package source.

    Picks up ``key="X"`` keyword arguments and the first argument to the
    ``W`` / ``W_scale`` / ``db`` / ``scale`` lookups.
    """

    known = weights().keys
    found: set[str] = set()
    for path in _python_files():
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            # Any SHOUTING_CASE literal that names a weight counts. Several
            # keys are chosen through a dict keyed on a classification rather
            # than written at the term site, so matching only ``key=`` and the
            # lookup calls would miss them and this test would fire on code
            # that is perfectly correct.
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in known:
                found.add(node.value)
    return found


def test_every_weight_key_used_in_code_exists_in_the_table() -> None:
    """A typo'd key must fail here, not score 0 dB in silence."""

    unknown = _referenced_keys() - weights().keys
    assert not unknown, f"terms reference weights that evidence_weights.yaml does not define: {sorted(unknown)}"


def test_every_weight_in_the_table_is_used_somewhere() -> None:
    """The reverse, so the file does not accumulate weights nothing reads."""

    unused = weights().keys - _referenced_keys()
    assert not unused, f"evidence_weights.yaml defines weights no term emits: {sorted(unused)}"


def test_no_key_belongs_to_two_families() -> None:
    """Overlapping families would make the order of clamping matter."""

    seen: dict[str, str] = {}
    for name, fam in weights().families.items():
        for member in fam.members:
            assert member not in seen, f"{member} is in both {seen[member]} and {name}"
            seen[member] = name


def test_family_caps_bound_correlated_terms_in_both_directions() -> None:
    w = weights()

    # Incrimination: the three synthetic-track fingerprints are one fact.
    raw = [("SUB_NOISE_JITTER", 6.0), ("GRID_QUANTIZATION", 5.0), ("CONSTANT_DELTA", 6.0)]
    total, families = w.apply(raw)
    assert total == pytest.approx(w.families["synthetic_artefact"].cap)
    assert families[0].clamped and families[0].raw_db == pytest.approx(17.0)

    # Exculpation: three readings of one regional denial. This is the direction
    # that matters -- uncapped, it talks you out of a real spoofer sitting in a
    # jammed cell.
    total, families = w.apply(
        [
            ("REGIONAL_INTERFERENCE_ACTIVE", -7.0),
            ("NEIGHBOURHOOD_REGIONAL", -12.0),
            ("SELF_REPORTED_EPFS_TROUBLE", -5.0),
        ]
    )
    assert total == pytest.approx(w.families["environment"].cap)
    assert total > -24.0


def test_unfamilied_terms_are_summed_untouched() -> None:
    total, families = weights().apply([("STS_OUTSIDE_ANCHORAGE", 8.0), ("NIGHT_APPROACH", 3.0)])
    assert total == pytest.approx(11.0)
    assert families == []


def test_unknown_key_raises_rather_than_defaulting_to_zero() -> None:
    from maritime_sa.weights import UnknownWeightError

    with pytest.raises(UnknownWeightError):
        weights().db("NO_SUCH_TERM")


def test_computed_terms_refuse_a_scalar_lookup() -> None:
    from maritime_sa.weights import UnknownWeightError

    with pytest.raises(UnknownWeightError, match="computed term"):
        weights().db("GAP_UNEXPLAINED")
    assert weights().scale("GAP_UNEXPLAINED", "cap") == 10


def test_weights_hash_is_stable_and_reaches_the_ledger() -> None:
    assert weights().sha256 == weights().sha256
    assert weights().sha256.startswith("sha256:")

    led = EvidenceLedger(contact_id="C3")
    led.exculpatory("declared transit", -8.0, key="MANIFEST_TRANSIT_DECLARED")
    d = led.to_dict()
    assert d["weights_hash"] == weights().sha256
    assert d["weights_version"] == weights().version


def test_a_different_weight_file_produces_a_different_hash(tmp_path, monkeypatch) -> None:
    """The hash tracks the file, which is the entire point of stamping it."""

    from maritime_sa import weights as wmod

    default = wmod.weights()
    alt = tmp_path / "alt.yaml"
    alt.write_text(default.path.read_text() + "\n# a retune\n")

    monkeypatch.setenv(wmod.ENV_VAR, str(alt))
    retuned = wmod.weights()

    assert retuned.sha256 != default.sha256
    assert retuned.path == alt
    # Same values, different provenance -- which is exactly what the hash is for.
    assert retuned.scalars == default.scalars
