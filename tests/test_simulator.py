import csv
from datetime import datetime, timedelta
import json

import pytest

from simulator.simulate import CONTEXT_FIELDS, CONTROLS_FILE, managed_power, power_retention, simulate


@pytest.mark.parametrize("profile", ["benchmark", "stress", "managed", "contextual"])
def test_same_seed_produces_identical_files(tmp_path, profile):
    first, second = tmp_path / "first", tmp_path / "second"
    for directory in (first, second):
        simulate(directory, days=2, stations=20, seed=1, profile=profile)
    expected = {"stations.csv", "incidents.csv", "events-2025-01-01.csv",
                "events-2025-01-02.csv", "simulation.json"}
    if profile in {"managed", "contextual"}:
        expected.add(CONTROLS_FILE)
    assert {path.name for path in first.iterdir()} == expected
    assert {path.name for path in second.iterdir()} == expected
    for filename in expected:
        assert (first / filename).read_bytes() == (second / filename).read_bytes()
    manifest = json.loads((first / "simulation.json").read_text())
    assert manifest.get("profile", "benchmark") == profile

    if profile != "benchmark":
        with (first / "incidents.csv").open(newline="") as handle:
            drops = [row for row in csv.DictReader(handle) if row["incident_type"] == "power_drop"]
        assert drops
        for drop in drops:
            duration = datetime.fromisoformat(drop["end_ts"]) - datetime.fromisoformat(drop["start_ts"])
            assert timedelta(hours=1) <= duration <= timedelta(hours=2)
    if profile in {"managed", "contextual"}:
        with (first / CONTROLS_FILE).open(newline="") as handle:
            windows = list(csv.DictReader(handle))
        assert {window["control_type"] for window in windows} == {"charge_taper", "commanded_limit"}
        assert all(window["start_ts"] < window["end_ts"] for window in windows)
    if profile == "contextual":
        with (first / "events-2025-01-01.csv").open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        charging = next(row for row in rows if row["event_type"] == "heartbeat" and row["status"] == "charging")
        assert all(float(charging[field]) > 0 for field in CONTEXT_FIELDS)


def test_gradual_loss_reaches_the_same_endpoint_as_a_step_drop():
    ramp = [power_retention(tick, 10, 22, retained=0.4, gradual=True) for tick in range(10, 22)]
    assert ramp == pytest.approx([0.95 - step * 0.05 for step in range(12)])
    assert power_retention(10, 10, 22, retained=0.4, gradual=False) == 0.4


def test_managed_power_flags_taper_and_effective_site_limits():
    assert managed_power(80, 100, 202, 193, 204, 0, 202, 0) == (48, True, False)
    assert managed_power(80, 100, 205, 196, 207, 0, 205, 0) == (45, True, True)
    assert managed_power(40, 100, 205, 201, 209, 0, 205, 0) == (40, False, False)
