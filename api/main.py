from collections.abc import Iterator
from datetime import datetime
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from psycopg import Connection
from psycopg.rows import dict_row
from pydantic import BaseModel

from ingest.db import connect

app = FastAPI(title="Station Pulse", version="1.0.0")


class Station(BaseModel):
    station_id: str
    station_type: str
    rated_kw: float
    site: str
    status: Literal["online", "offline"]
    last_heartbeat: datetime | None


class Alert(BaseModel):
    alert_id: int
    station_id: str
    alert_ts: datetime
    source: Literal["rule", "model"]
    alert_type: str
    status: str


class Hour(BaseModel):
    hour: datetime
    avg_power_kw: float | None
    max_temp_c: float | None
    uptime_pct: float


class StationHealth(BaseModel):
    station: Station
    series: list[Hour]
    alerts: list[Alert]


class Summary(BaseModel):
    stations_total: int
    stations_online: int
    stations_online_pct: float
    active_alerts: int
    energy_today_kwh: float
    as_of: datetime | None


class QualityCheck(BaseModel):
    name: str
    status: str
    failures: int | None = None
    message: str | None = None


class QualityRun(BaseModel):
    finished_at: datetime
    status: str
    tests: list[QualityCheck]
    quarantine: dict[str, int]


def database() -> Iterator[Connection]:
    with connect(row_factory=dict_row) as conn:
        yield conn


db = Depends(database)
STATIONS = """
    with latest as (select max(event_ts) as as_of from staging.stg_events)
    select d.station_id, d.station_type, d.rated_kw, d.site, heartbeat.last_heartbeat,
           case when heartbeat.last_heartbeat >= latest.as_of - interval '15 minutes'
               then 'online' else 'offline' end as status
    from marts.dim_station d cross join latest
    left join lateral (
        select event_ts as last_heartbeat from staging.stg_events
        where station_id = d.station_id and event_type = 'heartbeat'
        order by event_ts desc limit 1
    ) heartbeat on true
"""


@app.get("/stations", response_model=list[Station])
def stations(conn: Connection = db):
    return conn.execute(STATIONS + " order by d.station_id").fetchall()


@app.get("/stations/{station_id}/health", response_model=StationHealth)
def station_health(station_id: str, conn: Connection = db):
    station = conn.execute(STATIONS + " where d.station_id = %s", (station_id,)).fetchone()
    if station is None:
        raise HTTPException(status_code=404, detail="Station not found")
    series = conn.execute(
        "select hour, avg_power_kw, max_temp_c, uptime_pct from marts.fct_station_hourly "
        "where station_id = %s order by hour desc limit 24", (station_id,),
    ).fetchall()
    alerts = conn.execute(
        "select * from ops.alerts where station_id = %s and status = 'open' "
        "order by alert_ts desc, alert_id desc", (station_id,),
    ).fetchall()
    return {"station": station, "series": list(reversed(series)), "alerts": alerts}


@app.get("/alerts", response_model=list[Alert])
def alerts(status: Literal["open", "closed"] | None = "open", conn: Connection = db):
    return conn.execute(
        "select * from ops.alerts where (%s::text is null or status = %s) "
        "order by alert_ts desc, alert_id desc", (status, status),
    ).fetchall()


@app.get("/metrics/summary", response_model=Summary)
def summary(conn: Connection = db):
    as_of = conn.execute("select max(event_ts) as value from staging.stg_events").fetchone()["value"]
    fleet = conn.execute(
        "select count(*) as stations_total, count(*) filter (where status = 'online') as stations_online "
        f"from ({STATIONS}) fleet"
    ).fetchone()
    totals = conn.execute(
        "select (select count(*) from ops.alerts where status = 'open') as active_alerts, "
        "coalesce((select sum(energy_kwh) from marts.fct_station_daily "
        "where date = (%s::timestamptz at time zone 'UTC')::date), 0) as energy_today_kwh",
        (as_of,),
    ).fetchone()
    total = fleet["stations_total"]
    return {**fleet, **totals, "as_of": as_of,
            "stations_online_pct": 100 * fleet["stations_online"] / total if total else 0}


@app.get("/quality/latest", response_model=QualityRun | None)
def quality(conn: Connection = db):
    return conn.execute(
        "select finished_at, status, tests, quarantine from ops.quality_runs order by run_id desc limit 1"
    ).fetchone()


@app.get("/healthz", include_in_schema=False)
def healthz(conn: Connection = db):
    conn.execute("select 1")
    return Response(status_code=204)
