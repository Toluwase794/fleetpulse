from datetime import datetime, timedelta, timezone

from detection.evaluate import score
from detection.rules import station_alerts

START = datetime(2025, 1, 1, tzinfo=timezone.utc)


def at(minutes):
    return START + timedelta(minutes=minutes)


def test_rules_emit_at_thresholds():
    rows = [("A", at(minute), power, temperature, "charging")
            for minute, power, temperature in (
                (0, 20, 25), (5, 20, 25), (10, 20, 25), (15, 10, 62), (20, 10, 65), (40, 20, 25)
            )]
    assert list(station_alerts("A", rows, START, at(40))) == [
        ("A", at(15), "power_drop"), ("A", at(20), "overheat"),
        ("A", at(35) + timedelta(seconds=1), "silent"),
    ]


def test_evaluation_counts_incidents_and_uses_first_match():
    incidents = [("A", "overheat", at(10), at(20)), ("B", "silent", at(10), at(20))]
    alerts = [("A", at(15), "rule", "overheat"), ("A", at(5), "rule", "overheat"),
              ("A", at(51), "rule", "overheat"), ("C", at(10), "rule", "silent")]
    assert score(incidents, alerts)["overall"] == {
        "incidents": 2, "tp": 1, "fp": 2, "fn": 1, "precision": 1 / 3,
        "recall": 0.5, "f1": 0.4, "median_delay_minutes": -5,
    }
