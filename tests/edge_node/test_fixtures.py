from pathlib import Path

import pytest

from maritime_sa.edge_node.fixtures import FixtureError, load_scenario


ROOT = Path(__file__).parents[2] / "fixtures"


def test_scenario_a_loads_from_the_closed_catalog():
    scenario = load_scenario(ROOT, "scenario-a-01")

    assert scenario.manifest.scenario_id == "scenario-a-01"
    assert scenario.manifest.optical_model.runtime == "REPLAYED_MODEL_OUTPUT"
    assert len(scenario.rf_events) == 1
    assert scenario.eo_detections[0].source_label == "SIMULATED"


def test_unknown_scenario_is_not_a_filesystem_probe():
    with pytest.raises(FixtureError, match="SCENARIO_NOT_FOUND"):
        load_scenario(ROOT, "../etc")


def test_mutated_fixture_fails_hash_validation(tmp_path: Path):
    source = ROOT / "scenario-a-01"
    target = tmp_path / "fixtures" / "scenario-a-01"
    target.mkdir(parents=True)
    for path in source.iterdir():
        target.joinpath(path.name).write_bytes(path.read_bytes())
    target.joinpath("rf-events.json").write_text("[]", encoding="utf-8")

    with pytest.raises(FixtureError, match="HASH_MISMATCH"):
        load_scenario(tmp_path / "fixtures", "scenario-a-01")
