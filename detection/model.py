from datetime import timedelta

from sklearn.ensemble import IsolationForest

from detection.alerts import holdout_start, save_alerts
from ingest.db import connect

MODEL_FEATURES = """
    coalesce(avg_power_kw, 0), coalesce(std_power_kw, 0), coalesce(max_temp_c, 0),
    event_count, error_count
"""


def detect():
    with connect() as conn:
        cutoff = holdout_start(conn)
        if cutoff is None:
            return 0
        test = conn.execute(
            f"select station_id, hour, {MODEL_FEATURES} from marts.fct_station_hourly "
            "where hour >= %s and hour < %s order by hour, station_id",
            (cutoff, cutoff + timedelta(days=10)),
        ).fetchall()
        if not test:
            print("Model needs telemetry from day 21 onward")
            return 0
        train = conn.execute(
            f"select {MODEL_FEATURES} from marts.fct_station_hourly "
            "where hour < %s order by hour, station_id", (cutoff,),
        ).fetchall()
        forest = IsolationForest(contamination=0.02, random_state=42, n_jobs=2)
        flags = forest.fit(train).predict([row[2:] for row in test])
        alerts = [(station, hour + timedelta(hours=1), "hourly_anomaly")
                  for (station, hour, *_), flag in zip(test, flags, strict=True) if flag == -1]
        save_alerts(conn, "model", alerts)
        return len(alerts)


if __name__ == "__main__":
    print(f"Isolation Forest flagged {detect():,} alerts")
