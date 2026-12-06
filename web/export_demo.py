"""Export the public demo from a loaded, default Station Pulse benchmark."""

from datetime import datetime, timedelta
import json
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import app
from ingest.db import connect

STATION_IDS = ("ST-0037", "ST-0063", "ST-0077", "ST-0105", "ST-0121", "ST-0156")
WALKTHROUGH_STATION = "ST-0037"


def get(client, path):
    response = client.get(path)
    response.raise_for_status()
    return response.json()


def export():
    with TestClient(app) as client:
        benchmark = get(client, "/metrics/summary")
        health = [get(client, f"/stations/{station_id}/health") for station_id in STATION_IDS]
        quality = get(client, "/quality/latest")
    if benchmark["stations_total"] != 300 or not quality or quality["status"] != "pass":
        raise ValueError("Load the default benchmark and run a passing quality check before exporting.")

    as_of = datetime.fromisoformat(benchmark["as_of"])
    end = as_of.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    start = end - timedelta(days=1)
    for station in health:
        station["alerts"] = [
            alert for alert in station["alerts"]
            if start <= datetime.fromisoformat(alert["alert_ts"]) <= end
        ]
    alerts = sorted(
        (alert for station in health for alert in station["alerts"]),
        key=lambda alert: (alert["alert_ts"], alert["alert_id"]), reverse=True,
    )
    example = next(item for item in health if item["station"]["station_id"] == WALKTHROUGH_STATION)
    overheat = next((alert for alert in example["alerts"] if alert["alert_type"] == "overheat"), None)
    peak = max(hour["max_temp_c"] for hour in example["series"] if hour["max_temp_c"] is not None)
    if not overheat or peak <= 60:
        raise ValueError(f"The benchmark must include the overheating alert and spike at {WALKTHROUGH_STATION}.")

    with connect() as conn:
        energy = conn.execute(
            "select coalesce(sum(energy_kwh), 0) from marts.fct_station_daily "
            "where station_id = any(%s) and date = %s", (list(STATION_IDS), as_of.date()),
        ).fetchone()[0]
    stations = [item["station"] for item in health]
    online = sum(station["status"] == "online" for station in stations)
    snapshot = {
        "benchmarkStations": benchmark["stations_total"],
        "walkthrough": {"stationId": WALKTHROUGH_STATION, "alertTs": overheat["alert_ts"], "peakC": peak},
        "summary": {
            "stations_total": len(stations), "stations_online": online,
            "stations_online_pct": 100 * online / len(stations),
            "energy_today_kwh": energy, "as_of": benchmark["as_of"],
        },
        "alerts": alerts,
        "health": health,
        "quality": quality,
    }
    path = Path(__file__).with_name("src") / "demo-snapshot.json"
    path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    print(f"Exported {len(stations)} stations and {len(alerts)} alerts to {path}")


if __name__ == "__main__":
    export()
