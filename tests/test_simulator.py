from simulator.simulate import simulate


def test_same_seed_produces_identical_files(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    for directory in (first, second):
        simulate(directory, days=2, stations=20, seed=1)
    expected = {"stations.csv", "incidents.csv", "events-2025-01-01.csv",
                "events-2025-01-02.csv", "simulation.json"}
    assert {path.name for path in first.iterdir()} == expected
    assert {path.name for path in second.iterdir()} == expected
    for filename in expected:
        assert (first / filename).read_bytes() == (second / filename).read_bytes()
