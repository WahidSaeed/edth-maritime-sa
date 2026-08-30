"""§12: import-boundary, no-outbound-network, blindness, association ambiguity,
card schema enforcement."""
import ast
import pathlib

import pytest

from trustline.enums import Observability, Verdict
from trustline.evidence.card import EmptyEvidenceError, EvidenceCard, inputs_digest
from trustline.geo import destination
from trustline.integrity.discriminator import discriminate
from trustline.integrity.identity import validate_identity
from trustline.vision.association import Candidate, associate
from trustline.vision.geometry import CameraSite
from trustline.vision.visibility import frame_visibility, observability_from_visibility
from tests.conftest import T0
from tests.test_discriminator import char, nbhd, pis
from trustline.enums import CharacterClass, NeighborhoodClass

PKG = pathlib.Path(__file__).resolve().parents[1] / "trustline"
CLEAN = validate_identity(273123456, 9074729)
CAM = CameraSite("C", 46.42, 30.74, 42, 135, 55, 1920, 1080, 0.3)


def _imports(path):
    mods = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module)
    return mods


@pytest.mark.parametrize("pkg", ["integrity", "tracks"])
def test_no_forbidden_imports(pkg):
    forbidden = ("adapters.featherless", "ultralytics", "trustline.adapters.featherless")
    for f in (PKG / pkg).rglob("*.py"):
        for m in _imports(f):
            assert not any(bad in m for bad in forbidden), f"{f} imports {m}"


def test_no_outbound_network_outside_adapters():
    net = ("urllib.request", "requests", "httpx", "websockets", "aiohttp", "socket")
    for f in PKG.rglob("*.py"):
        if "adapters" in f.parts:
            continue
        for m in _imports(f):
            assert m not in net and not any(m.startswith(n + ".") for n in net), f"{f} imports {m}"


def test_blind_camera_never_trusted():
    vis = [frame_visibility(5.0, 3.0, False) for _ in range(10)]
    obs = observability_from_visibility(vis)
    assert obs is Observability.BLIND
    r = discriminate(1, observability=obs, pis=pis(0.05), identity=CLEAN)
    assert r.verdict is Verdict.ABSTAIN


def test_association_ambiguity_emits_nothing():
    p1 = destination(CAM.lonlat, 135.0, 10_000)
    p2 = destination(CAM.lonlat, 135.4, 10_500)
    a = associate(CAM, 135.0, 0.5, [Candidate(1, p1), Candidate(2, p2)])
    assert a.mmsi is None and a.association_conf == 0.0 and "multiple" in a.reason


def test_card_requires_nonempty_rejected_and_limits():
    r = discriminate(1, observability=Observability.FULL, pis=pis(0.1), identity=CLEAN)
    card = EvidenceCard(1, T0, r, inputs_digest(["ais_message:1"]))
    d = card.to_dict()
    assert d["considered_and_rejected"] and d["limits"] and d["weights_hash"].startswith("sha256:")
    r.rejected.clear()
    with pytest.raises(EmptyEvidenceError):
        card.to_dict()
