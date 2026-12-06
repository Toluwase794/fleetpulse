{{ config(materialized='incremental', unique_key=['station_id', 'hour'],
          incremental_strategy='delete+insert',
          indexes=[{'columns': ['station_id', 'hour'], 'unique': true}]) }}

with events as (
    select *, date_trunc('hour', event_ts, 'UTC') as hour
    from {{ ref('stg_events') }}
), limits as (
    select min(hour) as first_hour, max(hour) as last_hour from events
), hours as (
    select station_id, hour
    from limits
    cross join lateral generate_series(first_hour, last_hour, interval '1 hour') as series(hour)
    cross join {{ ref('dim_station') }}
    {% if is_incremental() %}
    where hour > last_hour - interval '24 hours'
    union
    select station_id, hour from events
    where ingested_at >= (select coalesce(max(last_ingested_at), '-infinity') from {{ this }})
    union
    select station.station_id, hour
    from limits
    cross join lateral generate_series(first_hour, last_hour, interval '1 hour') as series(hour)
    cross join {{ ref('dim_station') }} station
    left join {{ this }} existing using (station_id, hour)
    where existing.station_id is null
    {% endif %}
)
select hours.station_id, hours.hour,
    avg(events.power_kw) filter (where event_type = 'heartbeat') as avg_power_kw,
    stddev_pop(events.power_kw) filter (where event_type = 'heartbeat') as std_power_kw,
    max(events.temp_c) as max_temp_c, count(events.event_id) as event_count,
    count(*) filter (where event_type = 'fault' or error_code is not null) as error_count,
    least(100.0, 100.0 * count(distinct events.event_ts) filter (where event_type = 'heartbeat') / 12) as uptime_pct,
    max(events.ingested_at) as last_ingested_at
from hours left join events using (station_id, hour)
group by hours.station_id, hours.hour
