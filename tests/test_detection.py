from datetime import datetime, timedelta, timezone

from detection.calibrate import above_threshold, select_threshold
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


def test_calibration_prioritizes_additional_incidents_and_shares_false_alert_budget():
    incidents = [("A", "overheat", at(10), at(20)), ("B", "silent", at(10), at(20))]
    rules = [("A", at(10), "rule", "overheat"), ("X", at(10), "rule", "silent")]
    known = ("A", at(12), "model", "hourly_anomaly")
    extra = ("B", at(15), "model", "hourly_anomaly")
    unrelated = ("C", at(15), "model", "hourly_anomaly")
    ranked = [(0.9, known), (0.7, extra), (0.5, unrelated)]
    threshold, objective = select_threshold(incidents, rules, ranked, budget=1)
    assert (threshold, objective) == (0.7, (1, 2, 0))
    assert above_threshold(ranked, threshold) == [known, extra]


def test_calibration_keeps_tied_scores_together_and_can_abstain():
    incidents = [("A", "overheat", at(10), at(20))]
    ranked = [(0.9, ("A", at(10), "model", "hourly_anomaly")),
              (0.9, ("B", at(10), "model", "hourly_anomaly"))]
    threshold, objective = select_threshold(incidents, [], ranked, budget=0)
    assert (threshold, objective) == (None, (0, 0, 0))
    assert above_threshold(ranked, threshold) == []
