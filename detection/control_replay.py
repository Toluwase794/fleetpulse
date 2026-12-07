"""Attribute unmatched alerts to simulated healthy control windows."""

from collections import defaultdict
import csv
from datetime import datetime

from detection.evaluate import match_alerts
from simulator.simulate import CONTROL_TYPES


def read_controls(path, start, end):
    by_station = defaultdict(list)
    counts = dict.fromkeys(CONTROL_TYPES, 0)
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            kind = row["control_type"]
            first, last = (datetime.fromisoformat(row[field]) for field in ("start_ts", "end_ts"))
            if kind not in counts or first >= last:
                raise ValueError(f"Invalid control interval in {path}: {row}")
            if first <= end and last > start:
                counts[kind] += 1
                by_station[row["station_id"]].append((kind, first, last))
    return by_station, counts


def false_alert_context(incidents, alerts, controls):
    counts = dict.fromkeys((*CONTROL_TYPES, "both", "outside_controls"), 0)
    for alert in alerts:
        matches, _ = match_alerts(incidents, (alert,))
        if matches:
            continue
        station, stamp, _, _ = alert
        active = {kind for kind, first, last in controls.get(station, ()) if first <= stamp < last}
        label = "both" if len(active) > 1 else next(iter(active), "outside_controls")
        counts[label] += 1
    return counts
