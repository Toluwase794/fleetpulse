"""Compare a session-relative power-loss rule with the existing alert policy."""

import argparse
from collections import deque
from datetime import timedelta, timezone
from itertools import groupby, product
import json
from pathlib import Path
from statistics import median

from detection.alerts import holdout_start
from detection.control_replay import false_alert_context, read_controls
from detection.evaluate import EARLY, LATE, holdout_labels, match_alerts, score
from detection.rules import SILENCE, STEP
from ingest.db import connect

LOSS_PERCENTAGES = range(20, 61, 5)
CONSECUTIVE_READINGS = (2, 3, 4)
POLICIES = tuple(product(LOSS_PERCENTAGES, CONSECUTIVE_READINGS))
VALIDATED_POLICY = (20, 3)


def charging_sessions(rows):
    samples = []
    for _, stamp, event_type, power, status in rows:
        charging = event_type == "heartbeat" and status == "charging"
        if samples and (not charging or stamp - samples[-1][0] >= SILENCE):
            yield samples
            samples = []
        if charging:
            samples.append((stamp, power))
    if samples:
        yield samples


def session_alerts(samples, policies):
    """Yield the first threshold crossing for each policy in a charging session."""
    baseline_window = deque(maxlen=3)
    baseline = None
    previous = None
    streaks = dict.fromkeys({loss for loss, _ in policies}, 0)
    pending = set(policies)
    for stamp, power in samples:
        if previous is not None and stamp - previous != STEP:
            baseline_window.clear()
            streaks = dict.fromkeys(streaks, 0)
        previous = stamp
        if baseline is None:
            if stamp - samples[0][0] > 5 * STEP:
                return
            baseline_window.append(power)
            if len(baseline_window) == 3:
                middle = median(baseline_window)
                if middle > 0 and max(baseline_window) - min(baseline_window) <= 0.1 * middle:
                    baseline = middle
            continue

        for loss in streaks:
            streaks[loss] = streaks[loss] + 1 if power <= baseline * (100 - loss) / 100 else 0
            crossed = (loss, streaks[loss])
            if crossed in pending:
                pending.remove(crossed)
                yield crossed, stamp
        if not pending:
            return


def read_holdout(database, policies):
    alerts = {policy: [] for policy in policies}
    with connect(dbname=database) as conn:
        start = holdout_start(conn)
        if start is None:
            raise ValueError(f"{database} has no hourly telemetry")
        end = start + timedelta(days=10)
        rows = conn.execute(
            "select count(*) from marts.fct_station_hourly where hour >= %s and hour < %s",
            (start, end),
        ).fetchone()[0]
        if rows != 72_000:
            raise ValueError(f"{database} must contain a complete 300-station holdout")
        incidents, rules = holdout_labels(conn, start, end)
        if not policies:
            return incidents, rules, alerts
        with conn.cursor(name="session_baseline_events") as cur:
            cur.itersize = 20_000
            cur.execute(
                "select station_id, event_ts, event_type, power_kw, status from staging.stg_events "
                "where event_type in ('heartbeat', 'session_start', 'session_end') "
                "and event_ts >= %s and event_ts <= %s "
                "order by station_id, event_ts, case event_type "
                "when 'session_end' then 0 when 'session_start' then 1 else 2 end, event_id",
                (start - timedelta(hours=3), end + LATE),
            )
            for station, events in groupby(cur, key=lambda row: row[0]):
                for session in charging_sessions(events):
                    for policy, stamp in session_alerts(session, policies):
                        if start - EARLY <= stamp <= end + LATE:
                            alerts[policy].append((station, stamp, "session_baseline", "power_drop"))
    return incidents, rules, alerts


def power_loss_hits(incidents, matched):
    return {index for index in matched if incidents[index][1] == "power_drop"}


def select_policy(incidents, rules, candidates, budget):
    rule_matches, rule_unmatched = match_alerts(incidents, rules)
    rule_hits = power_loss_hits(incidents, rule_matches)
    rule_fp = sum(rule_unmatched.values())
    selected = None
    best_key = (0, 0, 0)
    grid = []
    for policy, alerts in candidates.items():
        hits, unmatched = match_alerts(incidents, alerts)
        added = len(power_loss_hits(incidents, hits) - rule_hits)
        fp = rule_fp + sum(unmatched.values())
        grid.append({"loss_percent": policy[0], "consecutive_readings": policy[1],
                     "added_power_losses": added, "combined_false_alerts": fp})
        key = (added, -fp, -len(alerts))
        if fp <= budget and key > best_key:
            selected, best_key = policy, key
    return selected, grid


def results(incidents, rules, candidate, budget, *, replace_rolling=False):
    retained = [alert for alert in rules if alert[3] != "power_drop"] if replace_rolling else rules
    combined_alerts = retained + candidate
    baseline, _ = match_alerts(incidents, rules)
    combined, _ = match_alerts(incidents, combined_alerts)
    extra = power_loss_hits(incidents, combined) - power_loss_hits(incidents, baseline)
    metrics = {}
    policy_name = "replacement" if replace_rolling else "combined"
    for name, alerts in (("rules", rules), ("session_baseline", candidate), (policy_name, combined_alerts)):
        scored = score(incidents, alerts)
        metrics[name] = {"alerts": len(alerts), "within_budget": scored["overall"]["fp"] <= budget, **scored}
    report = {"policies": metrics, "additional_power_losses": [
        {"station": incidents[i][0], "start": incidents[i][2].astimezone(timezone.utc).isoformat(),
         "delay_minutes": combined[i]}
        for i in sorted(extra)
    ]}
    if replace_rolling:
        report["lost_incidents"] = [
            {"station": incidents[i][0], "type": incidents[i][1],
             "start": incidents[i][2].astimezone(timezone.utc).isoformat()}
            for i in sorted(baseline.keys() - combined.keys())
        ]
    return report


def replacement_experiment(test_db, budget, controls_path=None):
    if budget < 0:
        raise ValueError("The false-alert budget must be nonnegative")
    incidents, rules, candidates = read_holdout(test_db, (VALIDATED_POLICY,))
    candidate = candidates[VALIDATED_POLICY]
    report = {
        "test_database": test_db,
        "false_alert_budget_per_holdout": budget,
        "frozen_policy": {"loss_percent": VALIDATED_POLICY[0], "consecutive_readings": VALIDATED_POLICY[1]},
        "test": results(incidents, rules, candidate, budget, replace_rolling=True),
    }
    if controls_path is not None:
        with connect(dbname=test_db) as conn:
            start = holdout_start(conn)
        controls, exposures = read_controls(controls_path, start - EARLY, start + timedelta(days=10) + LATE)
        retained = [alert for alert in rules if alert[3] != "power_drop"]
        report["healthy_controls"] = {
            "intervals": exposures,
            "false_alerts_by_context": {
                name: false_alert_context(incidents, alerts, controls)
                for name, alerts in (("rules", rules), ("session_baseline", candidate),
                                     ("replacement", retained + candidate))
            },
        }
    return report


def experiment(validation_db, test_db, budget):
    if validation_db == test_db or budget < 0:
        raise ValueError("Use two separate databases and a nonnegative false-alert budget")
    validation_truth, validation_rules, grid = read_holdout(validation_db, POLICIES)
    selected, scores = select_policy(validation_truth, validation_rules, grid, budget)
    # The validation choice is final before the test seed is read.
    test_truth, test_rules, test_alerts = read_holdout(test_db, (selected,) if selected else ())
    return {
        "validation_database": validation_db, "test_database": test_db,
        "false_alert_budget_per_holdout": budget, "validation_grid": scores,
        "selected_policy": {"loss_percent": selected[0], "consecutive_readings": selected[1]} if selected else None,
        "validation": results(validation_truth, validation_rules, grid.get(selected, []), budget),
        "test": results(test_truth, test_rules, test_alerts.get(selected, []), budget),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validation-db")
    parser.add_argument("--replace-rolling", action="store_true",
                        help="Use the previously validated policy in place of the rolling power-drop rule")
    parser.add_argument("--test-db", required=True)
    parser.add_argument("--controls", type=Path, help="Managed profile control log for false-alert attribution")
    parser.add_argument("--false-alert-budget", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.replace_rolling:
        if args.validation_db:
            parser.error("--replace-rolling uses a frozen policy and does not require a validation database")
        report = replacement_experiment(args.test_db, args.false_alert_budget, args.controls)
    else:
        if args.controls:
            parser.error("--controls requires --replace-rolling")
        if not args.validation_db:
            parser.error("--validation-db is required for the additive calibration experiment")
        report = experiment(args.validation_db, args.test_db, args.false_alert_budget)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    policy = report.get("frozen_policy", report.get("selected_policy"))
    print(f"Evaluated policy {policy}. Report: {args.out}")
