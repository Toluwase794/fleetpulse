create schema if not exists raw;
create schema if not exists ops;
create schema if not exists staging;
create schema if not exists marts;

create table if not exists raw.charging_events (
    event_id text, station_id text, event_ts text, event_type text, power_kw text,
    energy_kwh text, temp_c text, status text, error_code text, observed_ts text,
    batch_id bigint default current_setting('station_pulse.batch_id')::bigint,
    ingested_at timestamptz default statement_timestamp()
);

alter table raw.charging_events
    alter column batch_id set default current_setting('station_pulse.batch_id')::bigint,
    add column if not exists vehicle_request_kw text,
    add column if not exists site_limit_kw text;

create table if not exists raw.load_batches (
    batch_id bigint generated always as identity primary key,
    source_file text unique not null,
    row_count bigint not null default 0,
    loaded_at timestamptz not null default clock_timestamp()
);

create table if not exists raw.stations (
    station_id text primary key, station_type text not null,
    rated_kw double precision not null, site text not null
);

create table if not exists ops.incidents_truth (
    station_id text not null, incident_type text not null,
    start_ts timestamptz not null, end_ts timestamptz not null
);

create table if not exists ops.alerts (
    alert_id bigint generated always as identity primary key,
    station_id text not null, alert_ts timestamptz not null,
    source text not null, alert_type text not null,
    status text not null default 'open',
    unique (station_id, alert_ts, source, alert_type)
);

create table if not exists ops.quality_runs (
    run_id bigint generated always as identity primary key,
    finished_at timestamptz not null default clock_timestamp(),
    status text not null, tests jsonb not null, quarantine jsonb not null
);
