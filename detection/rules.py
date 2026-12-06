from collections import deque
from datetime import timedelta
from itertools import groupby
from statistics import median

from detection.alerts import save_alerts
from ingest.db import connect

SILENCE = timedelta(minutes=15, seconds=1)
STEP = timedelta(minutes=5)
WINDOW = timedelta(hours=1)


def station_alerts(station, rows, begin, end):
    previous = None
    active_power = deque()
    dropping = False
    hot_count = 0
    for _, stamp, power, temp, status in rows:
        deadline = (previous or begin) + SILENCE
        if previous is None:
            deadline -= STEP
        if stamp >= deadline:
            yield station, deadline, "silent"
        contiguous = previous is not None and stamp - previous == STEP
        if previous is not None and stamp - previous >= SILENCE:
            active_power.clear()
            dropping = False
        previous = stamp
        hot_count = (hot_count + 1 if contiguous else 1) if temp > 60 else 0
        if hot_count == 2:
            yield station, stamp, "overheat"

        if status != "charging":
            active_power.clear()
            dropping = False
            continue
        while active_power and active_power[0][0] < stamp - WINDOW:
            active_power.popleft()
        baseline = median(sample[1] for sample in active_power) if len(active_power) >= 3 else None
        is_drop = baseline is not None and power < 0.6 * baseline
        if is_drop and not dropping:
            yield station, stamp, "power_drop"
        dropping = is_drop
        active_power.append((stamp, power))

    deadline = (previous or (begin - STEP)) + SILENCE
    if deadline <= end:
        yield station, deadline, "silent"


def detect():
    with connect() as conn:
        begin = conn.execute("select min(hour) from marts.fct_station_hourly").fetchone()[0]
        end = conn.execute("select max(event_ts) from staging.stg_events").fetchone()[0]
        if begin is None:
            return 0
        stations = {row[0] for row in conn.execute("select station_id from marts.dim_station")}
        with conn.cursor(name="rule_heartbeats") as cursor:
            cursor.itersize = 20_000
            cursor.execute(
                "select station_id, event_ts, power_kw, temp_c, status from staging.stg_events "
                "where event_type = 'heartbeat' order by station_id, event_ts, event_id"
            )
            alerts = []
            for station, rows in groupby(cursor, key=lambda row: row[0]):
                stations.discard(station)
                alerts.extend(station_alerts(station, rows, begin, end))
            for station in sorted(stations):
                alerts.extend(station_alerts(station, [], begin, end))
        save_alerts(conn, "rule", alerts)
        return len(alerts)


if __name__ == "__main__":
    print(f"Rules flagged {detect():,} alerts")
