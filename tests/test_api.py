import os

from fastapi.testclient import TestClient
import pytest

from api.main import app

pytestmark = pytest.mark.skipif(
    os.getenv("STATION_PULSE_INTEGRATION") != "1", reason="Set STATION_PULSE_INTEGRATION=1 for a loaded database"
)


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_stations(client):
    response = client.get("/stations")
    assert response.status_code == 200
    stations = response.json()
    assert stations[0]["station_id"] == "ST-0001"
    assert stations[0]["rated_kw"] > 0
    assert all(item["status"] in {"online", "offline"} for item in stations)
    assert len(stations) == len({item["station_id"] for item in stations})


def test_station_health(client):
    response = client.get("/stations/ST-0001/health")
    assert response.status_code == 200
    health = response.json()
    assert health["station"]["station_id"] == "ST-0001"
    assert 1 <= len(health["series"]) <= 24
    assert [row["hour"] for row in health["series"]] == sorted(row["hour"] for row in health["series"])
    assert all(alert["station_id"] == "ST-0001" and alert["status"] == "open" for alert in health["alerts"])
    assert client.get("/stations/missing/health").status_code == 404


def test_alerts(client):
    response = client.get("/alerts?status=open")
    assert response.status_code == 200
    alerts = response.json()
    assert alerts
    assert all(alert["status"] == "open" for alert in alerts)
    assert client.get("/alerts?status=invalid").status_code == 422


def test_summary(client):
    response = client.get("/metrics/summary")
    assert response.status_code == 200
    summary = response.json()
    assert summary["stations_total"] == len(client.get("/stations").json())
    assert summary["stations_online_pct"] == pytest.approx(
        100 * summary["stations_online"] / summary["stations_total"]
    )
    assert summary["as_of"] and summary["energy_today_kwh"] > 0
    assert summary["active_alerts"] == len(client.get("/alerts?status=open").json())


def test_quality(client):
    response = client.get("/quality/latest")
    assert response.status_code == 200
    run = response.json()
    assert run["status"] in {"pass", "warn"}
    assert len(run["tests"]) == 13
    assert {test["name"] for test in run["tests"]} >= {"charging_events freshness", "quarantine_rate"}
    assert run["quarantine"]["invalid_power"] > 0
