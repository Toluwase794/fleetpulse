"""Attach EPFL session and one-minute context to the public shadow replay."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path

from openpyxl import load_workbook

MINUTE = timedelta(minutes=1)
REVIEW_WINDOW = 10 * MINUTE
SHORTFALL_RATIO = 0.8


def sessions(path):
    with path.open("rb") as handle:
        book = load_workbook(handle, read_only=True, data_only=True)
        try:
            rows = book["Session_data"].iter_rows(max_col=6, values_only=True)
            if next(rows) != ("Session", "CCS", "Arrival", "Departure", "Stay (min)", "Energy (Wh)"):
                raise ValueError("Unexpected EPFL session header")
            return {f"{plug}-{session}": (arrival, departure)
                    for session, plug, arrival, departure, _, _ in rows}
        finally:
            book.close()


def readings(path, wanted):
    found = defaultdict(dict)
    for sheet_name in ("CCS1", "CCS2"):
        with path.open("rb") as handle:
            book = load_workbook(handle, read_only=True, data_only=True)
            try:
                rows = book[sheet_name].iter_rows(max_col=11, values_only=True)
                header = next(rows)
                indices = [header.index(name) for name in
                           ("Date and time", "Session", "P (W)", "Pset (W)", "Preq (W)", "Energy (Wh)", "SOC (%)")]
                for row in rows:
                    stamp, session, power, limit, request, energy, soc = (row[index] for index in indices)
                    if session is None:
                        continue
                    station = f"{sheet_name}-{session}"
                    if station in wanted:
                        found[station][stamp] = (power, limit, request, energy, soc)
            finally:
                book.close()
    return found


def find_session(station, stamp, session_times, by_connector):
    exact = session_times.get(station)
    if exact and exact[0] <= stamp <= exact[1]:
        return station, *exact, "id_and_time"
    connector, _ = station.split("-", 1)
    matches = [(key, first, last) for key, first, last in by_connector[connector] if first <= stamp <= last]
    if len(matches) == 1:
        return *matches[0], "connector_and_time"
    return None, None, None, "unresolved_session"


def review(measurements, session_file, alerts_file, out):
    alerts = json.loads(alerts_file.read_text(encoding="utf-8"))["alerts"]
    wanted = {alert["station_id"] for alert in alerts}
    session_times = sessions(session_file)
    by_connector = defaultdict(list)
    for key, (arrival, departure) in session_times.items():
        by_connector[key.split("-", 1)[0]].append((key, arrival, departure))
    traces = readings(measurements, wanted)
    counts = Counter()
    joins = Counter()
    records = []
    for alert in alerts:
        station = alert["station_id"]
        stamp = datetime.fromisoformat(alert["alert_ts"]).replace(tzinfo=None)
        summary_id, arrival, departure, join = find_session(station, stamp, session_times, by_connector)
        joins[join] += 1
        power, limit, request, energy, soc = traces[station][stamp]
        following = [traces[station].get(stamp + i * MINUTE) for i in range(1, 11)]
        healthy_streak = 0
        recovered_after = None
        low_readings = 0
        for minute, point in enumerate(following, 1):
            healthy = False
            if point and all(value is not None for value in point[:3]):
                delivered, setpoint, requested = point[:3]
                target = min(setpoint, requested)
                if target > 0:
                    healthy = delivered > SHORTFALL_RATIO * target
                    low_readings += int(not healthy)
            healthy_streak = healthy_streak + 1 if healthy else 0
            if healthy_streak == 3 and recovered_after is None:
                recovered_after = minute
        if recovered_after is not None:
            category = "returned_above_threshold"
        elif low_readings == len(following):
            category = "remained_below_threshold"
        elif departure is not None and departure - stamp <= REVIEW_WINDOW:
            category = "session_ended_within_window"
        else:
            category = "inconclusive_within_window"
        counts[category] += 1
        known_energy = [point[3] for point in following if point and point[3] is not None]
        after_energy = (known_energy[-1] - energy) / 1000 if known_energy and energy is not None else None
        records.append({
            "connector_session": station,
            "session_summary_id": summary_id,
            "session_match": join,
            "alert_time_in_source_clock": stamp.isoformat(),
            "minutes_after_arrival": (stamp - arrival) // MINUTE if arrival is not None else None,
            "minutes_before_departure": (departure - stamp) // MINUTE if departure is not None else None,
            "measured_ac_kw": power / 1000,
            "vehicle_request_kw": request / 1000,
            "connector_setpoint_kw": limit / 1000,
            "soc_pct": soc,
            "post_alert_readings_below_threshold": low_readings,
            "minutes_to_confirm_recovery": recovered_after,
            "energy_in_following_readings_kwh": after_energy,
            "telemetry_observation": category,
            "operator_disposition": "",
            "operator_notes": "",
        })
    if not records:
        raise ValueError("The shadow report contains no candidate alerts")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)
    print(json.dumps({"reviewed": len(records), "session_matches": joins, "observations": counts}, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("measurements", type=Path)
    parser.add_argument("sessions", type=Path)
    parser.add_argument("alerts", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    review(args.measurements, args.sessions, args.alerts, args.out)
