"""Review shadow alerts against operator-supplied, connector-specific intervals."""

import argparse
from collections import defaultdict
import csv
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
import json
from pathlib import Path

from detection.shadow import parse_timestamp, read_recording, run_shadow

LOG_FIELDS = ("station_id", "start_ts", "end_ts", "event_code", "assessment", "reference")
ASSESSMENTS = {"unreviewed", "confirmed_power_fault", "expected_behavior"}


@dataclass(frozen=True, slots=True)
class ServiceInterval:
    station: str
    start: datetime
    end: datetime
    code: str
    assessment: str
    reference: str


def read_log(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not set(LOG_FIELDS).issubset(reader.fieldnames or ()):
            raise ValueError(f"Service log must include: {', '.join(LOG_FIELDS)}")
        for row in reader:
            station = row["station_id"].strip()
            start, end = (parse_timestamp(row[field]) for field in ("start_ts", "end_ts"))
            assessment = row["assessment"].strip() or "unreviewed"
            code = row["event_code"].strip()
            if (not station or not code or start is None or end is None or start >= end
                    or assessment not in ASSESSMENTS):
                raise ValueError(f"Invalid service interval at CSV line {reader.line_num}")
            yield ServiceInterval(station, start, end, code, assessment, row["reference"].strip())


def audit_alerts(alerts, entries, seen):
    by_station = defaultdict(list)
    for index, entry in enumerate(entries):
        by_station[entry.station].append((index, entry))
    hit = set()
    audit = []
    for station, stamp, source, kind in alerts:
        overlapping = [(index, event) for index, event in by_station[station] if event.start <= stamp < event.end]
        hit.update(index for index, _ in overlapping)
        audit.append({
            "station_id": station, "alert_ts": stamp.isoformat(), "source": source, "alert_type": kind,
            "overlapping_log_entries": [{"event_code": event.code, "assessment": event.assessment,
                                         "reference": event.reference} for _, event in overlapping],
        })
    missed = [
        {"station_id": entry.station, "start_ts": entry.start.isoformat(),
         "end_ts": entry.end.isoformat(), "reference": entry.reference}
        for index, entry in enumerate(entries)
        if entry.assessment == "confirmed_power_fault" and index not in hit
        and entry.station in seen and seen[entry.station][0] <= entry.start
        and entry.end <= seen[entry.station][1]
    ]
    return audit, missed


def observe(points, span):
    for point in points:
        if not span:
            span.extend((point.stamp, point.stamp))
        else:
            span[1] = point.stamp
        yield point


def pilot(recording, log):
    log_entries = list(read_log(log))
    coverage = {}
    bounds = {}
    alerts = []
    for station, points in groupby(read_recording(recording), key=lambda row: row.station):
        span = []
        counts, station_alerts = run_shadow(observe(points, span))
        bounds[station] = span
        charging = sum(count for status, count in counts.items() if status != "not_charging")
        coverage[station] = {
            "first_heartbeat": span[0].isoformat(), "last_heartbeat": span[1].isoformat(),
            "charging_heartbeats": charging, "usable_targets": counts["usable"],
            "usable_target_fraction": counts["usable"] / charging if charging else None,
            "target_status": dict(counts),
        }
        alerts.extend(station_alerts)
    if not coverage:
        raise ValueError("The pilot recording contains no heartbeats")
    audit, missed = audit_alerts(alerts, log_entries, bounds)
    return {
        "connector_coverage": coverage, "candidate_count": len(audit),
        "candidates_without_overlapping_log_entries": sum(not row["overlapping_log_entries"] for row in audit),
        "candidate_alerts": audit, "confirmed_fault_intervals_without_candidates": missed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recording", type=Path, required=True)
    parser.add_argument("--service-log", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.resolve() in {args.recording.resolve(), args.service_log.resolve()}:
        parser.error("Use a separate path for the report")
    report = pilot(args.recording, args.service_log)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Pilot review report: {args.out}")


if __name__ == "__main__":
    main()
