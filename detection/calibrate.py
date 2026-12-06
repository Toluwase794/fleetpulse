"""Compare frozen Isolation Forest thresholds on independent simulation seeds."""

import argparse
from datetime import timedelta
from itertools import groupby
import json
from pathlib import Path

from sklearn.ensemble import IsolationForest

from detection.alerts import holdout_start
from detection.evaluate import EARLY, LATE, match_alerts, score
from detection.model import MODEL_FEATURES
from ingest.db import connect

DAY = timedelta(days=1)
HOUR = timedelta(hours=1)


def read_dataset(database, training=False):
    with connect(dbname=database) as conn:
        cutoff = holdout_start(conn)
        if cutoff is None:
            raise ValueError(f"{database} has no hourly telemetry")
        start, end = (cutoff - 20 * DAY, cutoff) if training else (cutoff, cutoff + 10 * DAY)
        rows = conn.execute(
            f"select station_id, h.hour, {MODEL_FEATURES}, s.rated_kw "
            "from marts.fct_station_hourly h join marts.dim_station s using (station_id) "
            "where h.hour >= %s and h.hour < %s order by h.hour, station_id",
            (start, end),
        ).fetchall()
        if len(rows) != 300 * ((end - start) // HOUR):
            raise ValueError(f"{database} must have a complete 300-station benchmark for the selected window")
        if training:
            return rows
        incidents = conn.execute(
            "select station_id, incident_type, start_ts, end_ts from ops.incidents_truth "
            "where start_ts >= %s and start_ts < %s order by station_id, start_ts, incident_type",
            (start, end),
        ).fetchall()
        if not incidents:
            raise ValueError(f"{database} has no labeled incidents in days 21–30")
        rules = conn.execute(
            "select station_id, alert_ts, source, alert_type from ops.alerts "
            "where source = 'rule' and alert_ts >= %s and alert_ts <= %s",
            (start - EARLY, end + LATE),
        ).fetchall()
        if not rules:
            raise ValueError(f"{database} has no stored rule alerts. Run the rules detector first.")
    return rows, incidents, rules


def features(rows, normalize_power):
    if normalize_power:
        return [(mean / rated, deviation / rated, temp, count, errors)
                for _, _, mean, deviation, temp, count, errors, rated in rows]
    return [row[2:-1] for row in rows]


def rank_alerts(forest, rows, normalize_power):
    scores = -forest.score_samples(features(rows, normalize_power))
    return [
        (float(strength), (row[0], row[1] + HOUR, "model", "hourly_anomaly"))
        for row, strength in zip(rows, scores, strict=True)
    ]


def select_threshold(incidents, rules, ranked, budget):
    """Try complete score groups, including abstaining, with a cap shared with rules."""
    rule_hits, rule_unmatched = match_alerts(incidents, rules)
    rule_fp = sum(rule_unmatched.values())
    best_threshold = None
    best_key = (0, 0, 0)
    candidates = []
    ordered = sorted(ranked, key=lambda item: item[0], reverse=True)
    for strength, group in groupby(ordered, key=lambda item: item[0]):
        candidates.extend(alert for _, alert in group)
        hits, unmatched = match_alerts(incidents, candidates)
        fp = sum(unmatched.values())
        if rule_fp + fp > budget:
            break
        key = (len(hits.keys() - rule_hits.keys()), len(hits), -fp)
        if key > best_key:
            best_threshold, best_key = strength, key
    return best_threshold, best_key


def above_threshold(ranked, threshold):
    return [alert for strength, alert in ranked if threshold is not None and strength >= threshold]


def comparison(incidents, rules, model, raw_baseline, budget):
    rule_hits, _ = match_alerts(incidents, rules)
    model_hits, _ = match_alerts(incidents, model)
    added = model_hits.keys() - rule_hits.keys()
    results = {}
    for name, alerts in (
        ("rules", rules), ("uncalibrated_model", raw_baseline),
        ("calibrated_model", model), ("rules_plus_calibrated_model", rules + model),
    ):
        metrics = score(incidents, alerts)
        results[name] = {
            "alerts": len(alerts), "within_budget": metrics["overall"]["fp"] <= budget, **metrics,
        }
    return {"policies": results, "additional_incidents": [
        {"station": incidents[index][0], "type": incidents[index][1], "start": incidents[index][2].isoformat()}
        for index in sorted(added)
    ]}


def calibrate(train_db, validation_db, test_db, budget):
    if len({train_db, validation_db, test_db}) != 3 or budget < 0:
        raise ValueError("Use three separate databases and a nonnegative false-alert budget")

    train = read_dataset(train_db, training=True)
    validation, validation_truth, validation_rules = read_dataset(validation_db)
    choices = {}
    forests = {}
    ranked = {}
    for name, normalize in (("raw_power", False), ("rated_power_fraction", True)):
        forest = IsolationForest(contamination=0.02, random_state=42, n_jobs=2)
        forest.fit(features(train, normalize))
        forests[name] = forest
        ranked[name] = rank_alerts(forest, validation, normalize)
        threshold, key = select_threshold(validation_truth, validation_rules, ranked[name], budget)
        choices[name] = {"threshold": threshold, "validation_objective": key}

    selected = max(choices, key=lambda name: choices[name]["validation_objective"])
    threshold = choices[selected]["threshold"]
    # Only now, after the variant and threshold are fixed, read the test dataset.
    test, test_truth, test_rules = read_dataset(test_db)
    validation_model = above_threshold(ranked[selected], threshold)
    test_ranked = rank_alerts(forests[selected], test, selected == "rated_power_fraction")
    test_model = above_threshold(test_ranked, threshold)
    legacy_threshold = float(-forests["raw_power"].offset_)
    test_raw = test_ranked if selected == "raw_power" else rank_alerts(forests["raw_power"], test, False)
    return {
        "training_database": train_db, "training_hours": len(train),
        "validation_database": validation_db, "validation_hours": len(validation),
        "test_database": test_db, "test_hours": len(test),
        "false_alert_budget_per_holdout": budget, "candidates": choices,
        "selected_features": selected, "selected_threshold": threshold,
        "validation": comparison(validation_truth, validation_rules, validation_model,
                                 [alert for strength, alert in ranked["raw_power"] if strength > legacy_threshold], budget),
        "test": comparison(test_truth, test_rules, test_model,
                           [alert for strength, alert in test_raw if strength > legacy_threshold], budget),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-db", default="fleetpulse")
    parser.add_argument("--validation-db", required=True)
    parser.add_argument("--test-db", required=True)
    parser.add_argument("--false-alert-budget", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = calibrate(args.train_db, args.validation_db, args.test_db, args.false_alert_budget)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Scored the frozen {report['selected_features']} policy. Report: {args.out}")
