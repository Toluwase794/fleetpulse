from datetime import timedelta


def holdout_start(conn):
    first_hour = conn.execute("select min(hour) from marts.fct_station_hourly").fetchone()[0]
    return first_hour.replace(hour=0) + timedelta(days=20) if first_hour else None


def save_alerts(conn, source, alerts):
    with conn.cursor() as cur:
        cur.executemany(
            "insert into ops.alerts (station_id, alert_ts, source, alert_type) values (%s, %s, %s, %s) "
            "on conflict (station_id, alert_ts, source, alert_type) do nothing",
            [(station, timestamp, source, kind) for station, timestamp, kind in alerts],
        )
