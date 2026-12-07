"""Evaluate power delivery against the vehicle request and commanded site limit."""

import argparse
from datetime import timedelta, timezone
from itertools import groupby
import json
from pathlib import Path

from detection.alerts import holdout_start
from detection.control_replay import false_alert_context, read_controls
from detection.evaluate import EARLY, LATE
from detection.rules import STEP
from detection.session_baseline import VALIDATED_POLICY, read_holdout, results
from ingest.db import connect


def expected_alert_times(rows, policy=VALIDATED_POLICY):
    loss, consecutive = policy
    previous = None
    low = 0
    for _, stamp, power, status, request, limit in rows:
        if previous is not None and stamp - previous != STEP:
            low = 0
        previous = stamp
        if status != "charging" or request is None or limit is None or min(request, limit) <= 0:
            low = 0
            continue
        target = min(request, limit)
        low = low + 1 if power <= target * (100 - loss) / 100 else 0
        if low == consecutive:
            yield stamp


def read_expected_alerts(database):
    alerts = []
    with connect(dbname=database) as conn:
        start = holdout_start(conn)
        end = start + timedelta(days=10)
        complete, total = conn.execute(
            "select count(*) filter (where vehicle_request_kw is not null and site_limit_kw is not null), "
            "count(*) from staging.stg_events where event_type = 'heartbeat' and status = 'charging' "
            "and event_ts >= %s and event_ts < %s", (start, end),
        ).fetchone()
        if not complete:
            raise ValueError(f"{database} has no charging heartbeats with expected-power telemetry")
        with conn.cursor(name="expected_power_events") as cur:
            cur.itersize = 20_000
            cur.execute(
                "select station_id, event_ts, power_kw, status, vehicle_request_kw, site_limit_kw "
                "from staging.stg_events where event_type = 'heartbeat' and event_ts >= %s and event_ts <= %s "
                "order by station_id, event_ts, event_id",
                (start - EARLY - VALIDATED_POLICY[1] * STEP, end + LATE),
            )
            for station, rows in groupby(cur, key=lambda row: row[0]):
                alerts.extend((station, stamp, "expected_power", "power_drop")
                              for stamp in expected_alert_times(rows) if stamp >= start - EARLY)
    return start, end, complete, total, alerts


def faults_during_controls(incidents, alerts, controls):
    matched = []
    for station, kind, first, last in incidents:
        if kind != "power_drop":
            continue
        for control, begins, ends in controls.get(station, ()):
            if not begins <= first < ends:
                continue
            detected = next((stamp for name, stamp, _, _ in alerts
                             if name == station and first <= stamp < min(last, ends)), None)
            matched.append({
                "station": station, "control": control, "start": first.astimezone(timezone.utc).isoformat(),
                "detected_during_fault_and_control": detected is not None,
                "delay_minutes": (detected - first).total_seconds() / 60 if detected else None,
            })
    return matched


def experiment(test_db, controls_path, budget):
    if budget < 0:
        raise ValueError("The false-alert budget must be nonnegative")
    incidents, existing, historical = read_holdout(test_db, (VALIDATED_POLICY,))
    start, end, complete, total, candidate = read_expected_alerts(test_db)
    controls, exposures = read_controls(controls_path, start - EARLY, end + LATE)
    old_candidate = historical[VALIDATED_POLICY]
    contextual = results(incidents, existing, candidate, budget, replace_rolling=True)
    old = results(incidents, existing, old_candidate, budget, replace_rolling=True)
    kept = [alert for alert in existing if alert[3] != "power_drop"]
    return {
        "test_database": test_db, "false_alert_budget_per_holdout": budget,
        "policy": {"loss_percent": VALIDATED_POLICY[0], "consecutive_readings": VALIDATED_POLICY[1]},
        "charging_heartbeats": {"with_both_targets": complete, "total": total},
        "healthy_control_intervals": exposures,
        "faults_starting_during_controls": faults_during_controls(incidents, candidate, controls),
        "policies": {
            "existing_rules": contextual["policies"]["rules"],
            "session_baseline_replacement": old["policies"]["replacement"],
            "expected_power_replacement": contextual["policies"]["replacement"],
        },
        "expected_power_lost_incidents": contextual["lost_incidents"],
        "false_alerts_by_context": {
            "session_baseline_replacement": false_alert_context(incidents, kept + old_candidate, controls),
            "expected_power_replacement": false_alert_context(incidents, kept + candidate, controls),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-db", required=True)
    parser.add_argument("--controls", type=Path, required=True)
    parser.add_argument("--false-alert-budget", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = experiment(args.test_db, args.controls, args.false_alert_budget)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Expected-power replay report: {args.out}")
