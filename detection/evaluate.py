import argparse
from collections import defaultdict
from datetime import timedelta
import json
from pathlib import Path
from statistics import median

from detection.alerts import holdout_start
from ingest.db import connect

EARLY = timedelta(minutes=5)
LATE = timedelta(minutes=30)
TYPES = ("silent", "power_drop", "overheat")


def holdout_labels(conn, start, end):
    incidents = conn.execute(
        "select station_id, incident_type, start_ts, end_ts from ops.incidents_truth "
        "where start_ts >= %s and start_ts < %s order by station_id, start_ts, incident_type",
        (start, end),
    ).fetchall()
    rules = conn.execute(
        "select station_id, alert_ts, source, alert_type from ops.alerts "
        "where source = 'rule' and alert_ts >= %s and alert_ts <= %s",
        (start - EARLY, end + LATE),
    ).fetchall()
    if not incidents or not rules:
        raise ValueError("The holdout must contain labeled incidents and stored rule alerts.")
    return incidents, rules


def summarize(delays, total, false_positives):
    tp = len(delays)
    precision = tp / (tp + false_positives) if tp + false_positives else None
    recall = tp / total if total else None
    f1 = 2 * tp / (total + tp + false_positives) if total + tp + false_positives else None
    return {"incidents": total, "tp": tp, "fp": false_positives, "fn": total - tp,
            "precision": precision, "recall": recall, "f1": f1,
            "median_delay_minutes": median(delays) if delays else None}


def match_alerts(incidents, alerts):
    by_station = defaultdict(list)
    for index, (station, kind, start, end) in enumerate(incidents):
        by_station[station].append((index, kind, start, end))
    matched = {}
    unmatched = defaultdict(int)
    for station, timestamp, _, alert_type in sorted(alerts, key=lambda row: row[1]):
        hits = [(index, (timestamp - start).total_seconds() / 60)
                for index, _, start, end in by_station[station]
                if start - EARLY <= timestamp <= end + LATE]
        for index, delay in hits:
            matched.setdefault(index, delay)
        if not hits:
            unmatched[alert_type] += 1
    return matched, unmatched


def score(incidents, alerts):
    matched, unmatched = match_alerts(incidents, alerts)
    breakdown = {}
    for kind in TYPES:
        indexes = [index for index, incident in enumerate(incidents) if incident[1] == kind]
        breakdown[kind] = summarize(
            [matched[index] for index in indexes if index in matched], len(indexes),
            unmatched[kind] + unmatched["hourly_anomaly"],
        )
    return {"overall": summarize(list(matched.values()), len(incidents), sum(unmatched.values())),
            "by_incident_type": breakdown}


def evaluate():
    with connect() as conn:
        incidents = conn.execute(
            "select station_id, incident_type, start_ts, end_ts from ops.incidents_truth"
        ).fetchall()
        alerts = conn.execute(
            "select station_id, alert_ts, source, alert_type from ops.alerts"
        ).fetchall()
        cutoff = holdout_start(conn)
    report = {}
    scopes = {"full_period": (incidents, alerts)}
    if cutoff:
        end = cutoff + timedelta(days=10)
        scopes["holdout_days_21_to_30"] = (
            [row for row in incidents if cutoff <= row[2] < end],
            [row for row in alerts if cutoff - EARLY <= row[1] <= end + LATE],
        )
    for period, (truth, candidates) in scopes.items():
        report[period] = {
            source: score(truth, [row for row in candidates if row[2] == source or source == "combined"])
            for source in ("rule", "model", "combined")
        }
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    out = parser.parse_args().out
    report = json.dumps(evaluate(), indent=2)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report + "\n", encoding="utf-8")
    print(report)
