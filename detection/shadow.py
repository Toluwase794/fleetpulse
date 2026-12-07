"""Evaluate recorded charging heartbeats and write candidate alerts to a local file."""

import argparse
from collections import Counter
import csv
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from itertools import groupby
import json
from math import isfinite
from pathlib import Path
from random import Random

from detection.alerts import holdout_start
from detection.control_replay import read_controls
from detection.evaluate import EARLY, LATE, holdout_labels, score
from detection.expected_power import expected_alert_times, faults_during_controls
from detection.rules import STEP
from detection.session_baseline import VALIDATED_POLICY
from ingest.db import connect

FIELDS = (
    "station_id", "event_ts", "power_kw", "status", "vehicle_request_kw",
    "site_limit_kw", "vehicle_request_ts", "site_limit_ts",
)
MAX_TARGET_AGE = STEP
SCENARIOS = ("clean", "missing", "stale", "noisy", "mixed", "fault_dropout")


@dataclass(frozen=True, slots=True)
class Heartbeat:
    station: str
    stamp: datetime
    power: float
    status: str
    request: float | None
    limit: float | None
    request_time: datetime | None
    limit_time: datetime | None


def parse_timestamp(value):
    if not value:
        return None
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("Recording timestamps must include a UTC offset")
    return stamp.astimezone(timezone.utc)


def read_recording(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not set(FIELDS).issubset(reader.fieldnames or ()):
            raise ValueError(f"Recording must include: {', '.join(FIELDS)}")
        previous = None
        for row in reader:
            stamp = parse_timestamp(row["event_ts"])
            station = row["station_id"].strip()
            power = float(row["power_kw"])
            status = row["status"]
            if not station or stamp is None or not isfinite(power) or power < 0:
                raise ValueError(f"Invalid heartbeat at CSV line {reader.line_num}")
            if status not in {"charging", "idle", "faulted"}:
                raise ValueError(f"Invalid status at CSV line {reader.line_num}")
            key = (station, stamp)
            if previous is not None and key <= previous:
                raise ValueError("Sort the recording by station_id and event_ts and remove duplicate heartbeats")
            previous = key
            yield Heartbeat(station, stamp, power, status,
                            float(row["vehicle_request_kw"]) if row["vehicle_request_kw"] else None,
                            float(row["site_limit_kw"]) if row["site_limit_kw"] else None,
                            parse_timestamp(row["vehicle_request_ts"]), parse_timestamp(row["site_limit_ts"]))


def target_status(row):
    targets = (row.request, row.limit)
    times = (row.request_time, row.limit_time)
    if None in targets or None in times:
        return "missing"
    if any(not isfinite(value) or value < 0 for value in targets):
        return "invalid"
    if any(stamp > row.stamp for stamp in times):
        return "future"
    if any(row.stamp - stamp > MAX_TARGET_AGE for stamp in times):
        return "stale"
    return "usable" if min(targets) > 0 else "zero_target"


def detector_rows(rows, counts):
    for row in rows:
        status = target_status(row) if row.status == "charging" else "not_charging"
        counts[status] += 1
        request, limit = (row.request, row.limit) if status == "usable" else (None, None)
        yield row.station, row.stamp, row.power, row.status, request, limit


def run_shadow(rows):
    counts = Counter()
    alerts = []
    for station, points in groupby(rows, key=lambda row: row.station):
        alerts.extend((station, stamp, "expected_power", "power_drop")
                      for stamp in expected_alert_times(detector_rows(points, counts)))
    return counts, alerts


def perturb(rows, scenario, outages):
    previous = None
    blocks = Random(51)
    noise = Random(52)
    for row in rows:
        key = (row.station, int(row.stamp.timestamp()) // 1800)
        if key != previous:
            block = blocks.random()
            previous = key
        if row.status == "charging":
            if scenario in {"missing", "mixed"} and block < 0.02:
                row = replace(row, request=None, request_time=None)
            if scenario in {"stale", "mixed"} and 0.02 <= block < 0.04:
                row = replace(row, limit_time=row.stamp - timedelta(minutes=15))
            if scenario in {"noisy", "mixed"}:
                request = row.request * noise.uniform(0.85, 1.15) if row.request is not None else None
                limit = row.limit * noise.uniform(0.85, 1.15) if row.limit is not None else None
                row = replace(row, request=request, limit=limit)
            if scenario == "fault_dropout":
                for start, end, cause in outages.get(row.station, ()):
                    if start <= row.stamp < end:
                        if cause == "charge_taper":
                            row = replace(row, request=None, request_time=None)
                        else:
                            row = replace(row, limit_time=row.stamp - timedelta(minutes=15))
        yield row


def export_simulated_recording(database, path):
    with connect(dbname=database) as conn:
        conn.execute("set transaction read only")
        start = holdout_start(conn)
        if start is None:
            raise ValueError("The simulated database needs hourly marts")
        end = start + timedelta(days=10)
        incidents, rules = holdout_labels(conn, start, end)
        with conn.cursor(name="shadow_recording") as cur, path.open("w", encoding="utf-8", newline="") as handle:
            cur.itersize = 20_000
            cur.execute(
                "select station_id, event_ts, power_kw, status, vehicle_request_kw, site_limit_kw, "
                "case when vehicle_request_kw is not null then event_ts end, "
                "case when site_limit_kw is not null then event_ts end "
                "from staging.stg_events where event_type = 'heartbeat' and event_ts >= %s and event_ts <= %s "
                "order by station_id, event_ts, event_id",
                (start - EARLY - VALIDATED_POLICY[1] * STEP, end + LATE),
            )
            writer = csv.writer(handle)
            writer.writerow(FIELDS)
            writer.writerows(cur)
    return start, end, incidents, rules


def replay(database, controls_path, recording_path):
    start, end, incidents, rules = export_simulated_recording(database, recording_path)
    controls, _ = read_controls(controls_path, start - EARLY, end + LATE)
    kept = [alert for alert in rules if alert[3] != "power_drop"]
    outages = {}
    for kind in ("charge_taper", "commanded_limit"):
        cases = [(stamp, station, last) for station, fault, stamp, last in incidents if fault == "power_drop"
                 if any(control == kind and first <= stamp < stop
                        for control, first, stop in controls.get(station, ()))]
        if not cases:
            raise ValueError(f"Simulation has no power fault starting during {kind}")
        stamp, station, last = min(cases)
        outages.setdefault(station, []).append((stamp, last, kind))
    scenarios = {}
    for name in SCENARIOS:
        counts, alerts = run_shadow(perturb(read_recording(recording_path), name, outages))
        alerts = [alert for alert in alerts if alert[1] >= start - EARLY]
        scenarios[name] = {
            "target_status": dict(counts), "proposed_alerts": len(alerts),
            "replacement": score(incidents, kept + alerts),
            "faults_starting_during_controls": faults_during_controls(incidents, alerts, controls),
        }
    return {
        "source": "simulated_recording", "database": database,
        "max_target_age_minutes": MAX_TARGET_AGE // timedelta(minutes=1),
        "forced_outages": [
            {"station": station, "control": kind, "start": first.astimezone(timezone.utc).isoformat(),
             "end": last.astimezone(timezone.utc).isoformat()}
            for station, windows in sorted(outages.items()) for first, last, kind in windows
        ],
        "scenarios": scenarios,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recording", type=Path, required=True,
                        help="Timestamped heartbeat CSV, or its output path for the simulation replay")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--simulate-db", help="Explicitly export and perturb a simulated replay")
    parser.add_argument("--controls", type=Path, help="Control log from the simulated replay")
    args = parser.parse_args()
    if args.out.resolve() == args.recording.resolve():
        parser.error("Use separate recording and report paths")
    if bool(args.simulate_db) != bool(args.controls):
        parser.error("--simulate-db and --controls must be supplied together")
    if args.simulate_db:
        args.recording.parent.mkdir(parents=True, exist_ok=True)
        if args.recording.exists():
            parser.error("Use a new path for the exported simulated recording")
        report = replay(args.simulate_db, args.controls, args.recording)
    else:
        counts, alerts = run_shadow(read_recording(args.recording))
        if not counts:
            parser.error("The recording contains no heartbeats")
        report = {"target_status": dict(counts), "alerts": [
            {"station_id": station, "alert_ts": stamp.isoformat(), "source": source, "alert_type": kind}
            for station, stamp, source, kind in alerts
        ]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Shadow report: {args.out}")


if __name__ == "__main__":
    main()
