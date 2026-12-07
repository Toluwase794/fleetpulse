from datetime import datetime, timedelta, timezone
import csv

import pytest

from detection.calibrate import above_threshold, select_threshold
from detection.control_replay import false_alert_context
from detection.evaluate import score
from detection.expected_power import expected_alert_times, faults_during_controls
from detection.pilot import LOG_FIELDS, pilot
from detection.rules import station_alerts
from detection.session_baseline import charging_sessions, results, select_policy, session_alerts
from detection.shadow import FIELDS, Heartbeat, read_recording, run_shadow, target_status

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


def test_session_baseline_stays_fixed_and_requires_consecutive_readings():
    samples = [(at(minute), power) for minute, power in
               [(0, 98), (5, 100), (10, 102), (15, 68), (25, 66), (30, 60), (35, 61),
                (40, 95), (45, 67), (50, 61), (55, 60)]]
    assert list(session_alerts(samples, [(30, 2), (30, 3)])) == [
        ((30, 2), at(30)), ((30, 3), at(35)),
    ]


def test_explicit_session_boundaries_reset_the_baseline():
    events = [("A", at(minute), event_type, power, status) for minute, event_type, power, status in (
        (0, "heartbeat", 100, "charging"), (5, "heartbeat", 101, "charging"),
        (10, "session_end", 0, "idle"), (10, "session_start", 70, "charging"),
        (10, "heartbeat", 70, "charging"), (15, "heartbeat", 71, "charging"),
    )]
    assert list(charging_sessions(events)) == [
        [(at(0), 100), (at(5), 101)], [(at(10), 70), (at(15), 71)],
    ]


def test_session_policy_shares_the_rules_false_alert_budget():
    incidents = [("A", "power_drop", at(10), at(30)), ("B", "power_drop", at(10), at(30))]
    rules = [("X", at(15), "rule", "power_drop")]
    hit_a = ("A", at(20), "session_baseline", "power_drop")
    hit_b = ("B", at(20), "session_baseline", "power_drop")
    false = ("C", at(20), "session_baseline", "power_drop")
    candidates = {(20, 2): [hit_a, hit_b, false], (30, 3): [hit_a], (35, 3): []}
    assert select_policy(incidents, rules, candidates, budget=1)[0] == (30, 3)


def test_session_replacement_removes_rolling_alerts_and_scores_misses():
    incidents = [("A", "power_drop", at(10), at(30)), ("B", "power_drop", at(10), at(30)),
                 ("C", "silent", at(10), at(30)), ("D", "overheat", at(10), at(30))]
    rules = [("B", at(20), "rule", "power_drop"), ("X", at(20), "rule", "power_drop"),
             ("C", at(20), "rule", "silent"), ("D", at(20), "rule", "overheat"),
             ("Y", at(20), "rule", "silent")]
    candidate = [("A", at(25), "session_baseline", "power_drop")]

    report = results(incidents, rules, candidate, budget=1, replace_rolling=True)

    assert report["policies"]["rules"]["within_budget"] is False
    replacement = report["policies"]["replacement"]
    assert replacement["within_budget"] is True
    assert (replacement["overall"]["tp"], replacement["overall"]["fp"]) == (3, 1)
    assert [row["station"] for row in report["additional_power_losses"]] == ["A"]
    assert [row["station"] for row in report["lost_incidents"]] == ["B"]


def test_healthy_control_attribution_excludes_true_matches_and_respects_end_time():
    incidents = [("B", "power_drop", at(10), at(30))]
    alerts = [(station, at(minute), "session_baseline", "power_drop")
              for station, minute in (("A", 10), ("A", 15), ("A", 25), ("A", 30), ("B", 15))]
    controls = {
        "A": [("charge_taper", at(10), at(20)), ("commanded_limit", at(15), at(30))],
        "B": [("commanded_limit", at(10), at(30))],
    }
    assert false_alert_context(incidents, alerts, controls) == {
        "charge_taper": 1, "commanded_limit": 1, "both": 1, "outside_controls": 1,
    }


def test_expected_power_tracks_requests_and_limits_and_resets_when_context_is_missing():
    rows = [("A", at(minute), power, "charging", request, limit)
            for minute, power, request, limit in (
                (0, 80, 80, 100), (5, 50, 50, 100), (10, 40, 50, 40), (15, 35, 35, 40),
                (20, 20, 50, 40), (25, 20, None, 40), (30, 20, 50, 40),
                (35, 20, 50, 40), (40, 20, 50, 40), (45, 20, 50, 40),
            )]
    assert list(expected_alert_times(rows)) == [at(40)]


def test_control_fault_needs_alert_before_fault_and_control_end():
    incidents = [("A", "power_drop", at(10), at(25)), ("B", "power_drop", at(10), at(25))]
    alerts = [("A", at(20), "expected_power", "power_drop"), ("B", at(20), "expected_power", "power_drop")]
    controls = {"A": [("charge_taper", at(5), at(25))], "B": [("commanded_limit", at(0), at(20))]}
    matches = faults_during_controls(incidents, alerts, controls)
    assert [row["detected_during_fault_and_control"] for row in matches] == [True, False]


def test_shadow_rejects_old_future_and_missing_targets_and_resets_persistence():
    def reading(minute, request_time, limit_time):
        return Heartbeat("A", at(minute), 20, "charging", 50, 40, request_time, limit_time)

    points = [
        reading(0, at(0), at(0)),
        reading(5, at(0), at(5)),  # A target exactly one heartbeat old is usable.
        reading(10, at(0), at(10)),
        reading(15, at(15), at(20)),
        reading(20, None, at(20)),
        reading(25, at(25), at(25)),
        reading(30, at(30), at(30)),
        reading(35, at(35), at(35)),
    ]
    counts, alerts = run_shadow(points)
    assert counts == {"usable": 5, "stale": 1, "future": 1, "missing": 1}
    assert alerts == [("A", at(35), "expected_power", "power_drop")]


def test_shadow_rejects_nonfinite_targets_and_treats_zero_as_inactive():
    assert target_status(Heartbeat("A", at(0), 0, "charging", float("inf"), 40, at(0), at(0))) == "invalid"
    assert target_status(Heartbeat("A", at(0), 0, "charging", 50, 0, at(0), at(0))) == "zero_target"


def test_shadow_csv_preserves_independent_target_timestamps_and_rejects_duplicate_heartbeats(tmp_path):
    path = tmp_path / "recording.csv"
    row = ("A", at(5).isoformat(), 40, "charging", 50, 40, at(0).isoformat(), at(5).isoformat())
    with path.open("w", newline="") as handle:
        csv.writer(handle).writerows((FIELDS, row, row))
    points = read_recording(path)
    assert next(points) == Heartbeat("A", at(5), 40, "charging", 50, 40, at(0), at(5))
    with pytest.raises(ValueError, match="remove duplicate heartbeats"):
        next(points)


def test_operator_pilot_joins_by_connector_and_reports_unmatched_confirmed_faults(tmp_path):
    recording, log = tmp_path / "heartbeats.csv", tmp_path / "log.csv"
    with recording.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(FIELDS)
        for minute in range(0, 41, 5):
            stamp = at(minute).isoformat()
            if minute < 20:
                writer.writerow(("A", stamp, 20 if minute < 15 else 45, "charging",
                                 50, 50, at(minute - 1).isoformat(), stamp))
            else:
                writer.writerow(("A", stamp, 20, "charging", None, 50, None, stamp))
    with log.open("w", newline="") as handle:
        csv.writer(handle).writerows([
            LOG_FIELDS,
            ("A", at(10).isoformat(), at(15).isoformat(), "limit", "expected_behavior", "review-1"),
            ("A", at(20).isoformat(), at(35).isoformat(), "fault", "confirmed_power_fault", "review-2"),
            ("B", at(10).isoformat(), at(15).isoformat(), "fault", "confirmed_power_fault", "review-3"),
        ])

    report = pilot(recording, log)
    assert report["connector_coverage"]["A"]["usable_target_fraction"] == 4 / 9
    assert report["candidate_count"] == 1
    assert report["candidate_alerts"][0]["overlapping_log_entries"] == [
        {"event_code": "limit", "assessment": "expected_behavior", "reference": "review-1"},
    ]
    assert [item["reference"] for item in report["confirmed_fault_intervals_without_candidates"]] == ["review-2"]
