import csv
from datetime import datetime, timedelta
import json

import pytest

from simulator.simulate import power_retention, simulate


@pytest.mark.parametrize("profile", ["benchmark", "stress"])
def test_same_seed_produces_identical_files(tmp_path, profile):
    first, second = tmp_path / "first", tmp_path / "second"
    for directory in (first, second):
        simulate(directory, days=2, stations=20, seed=1, profile=profile)
    expected = {"stations.csv", "incidents.csv", "events-2025-01-01.csv",
                "events-2025-01-02.csv", "simulation.json"}
    assert {path.name for path in first.iterdir()} == expected
    assert {path.name for path in second.iterdir()} == expected
    for filename in expected:
        assert (first / filename).read_bytes() == (second / filename).read_bytes()
    manifest = json.loads((first / "simulation.json").read_text())
    assert manifest.get("profile", "benchmark") == profile

    if profile == "stress":
        with (first / "incidents.csv").open(newline="") as handle:
            drops = [row for row in csv.DictReader(handle) if row["incident_type"] == "power_drop"]
        assert drops
        for drop in drops:
            duration = datetime.fromisoformat(drop["end_ts"]) - datetime.fromisoformat(drop["start_ts"])
            assert timedelta(hours=1) <= duration <= timedelta(hours=2)


def test_gradual_loss_reaches_the_same_endpoint_as_a_step_drop():
    ramp = [power_retention(tick, 10, 22, retained=0.4, gradual=True) for tick in range(10, 22)]
    assert ramp == pytest.approx([0.95 - step * 0.05 for step in range(12)])
    assert power_retention(10, 10, 22, retained=0.4, gradual=False) == 0.4
