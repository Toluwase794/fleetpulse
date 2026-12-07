{{ config(indexes=[
    {'columns': ['station_id', 'event_ts']},
    {'columns': ['event_ts']}
]) }}

select event_id, station_id, typed_ts as event_ts, event_type, typed_power as power_kw,
    typed_energy as energy_kwh, typed_temp as temp_c, status, error_code,
    typed_observed as observed_ts, batch_id, ingested_at,
    typed_request as vehicle_request_kw, typed_limit as site_limit_kw
from {{ ref('classified_events') }}
where reason is null
