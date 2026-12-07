with ranked as (
    select *, row_number() over (
        partition by event_id, case when nullif(btrim(event_id), '') is null then ctid end
        order by ingested_at, batch_id, ctid
    ) as duplicate_rank
    from {{ source('raw', 'charging_events') }}
), typed as (
    select r.*, s.rated_kw,
        case when pg_input_is_valid(event_ts, 'timestamptz') then event_ts::timestamptz end as typed_ts,
        case when pg_input_is_valid(observed_ts, 'timestamptz') then observed_ts::timestamptz end as typed_observed,
        case when pg_input_is_valid(power_kw, 'double precision') then power_kw::double precision end as typed_power,
        case when pg_input_is_valid(energy_kwh, 'double precision') then energy_kwh::double precision end as typed_energy,
        case when pg_input_is_valid(temp_c, 'double precision') then temp_c::double precision end as typed_temp,
        case when pg_input_is_valid(vehicle_request_kw, 'double precision')
            then vehicle_request_kw::double precision end as typed_request,
        case when pg_input_is_valid(site_limit_kw, 'double precision')
            then site_limit_kw::double precision end as typed_limit
    from ranked r
    left join {{ source('raw', 'stations') }} s on r.station_id = s.station_id
    where duplicate_rank = 1
)
select *, case
    when nullif(btrim(event_id), '') is null then 'missing_event_id'
    when nullif(btrim(station_id), '') is null then 'missing_station_id'
    when rated_kw is null then 'unknown_station'
    when typed_ts is null or not isfinite(typed_ts) then 'invalid_event_ts'
    when typed_observed is null or not isfinite(typed_observed) or typed_observed < typed_ts then 'invalid_observed_ts'
    when typed_power is null or typed_power not between 0 and 1.5 * rated_kw then 'invalid_power'
    when nullif(btrim(vehicle_request_kw), '') is not null
        and (typed_request is null or typed_request not between 0 and 1.5 * rated_kw)
        then 'invalid_vehicle_request'
    when nullif(btrim(site_limit_kw), '') is not null
        and (typed_limit is null or typed_limit not between 0 and 1.5 * rated_kw) then 'invalid_site_limit'
    when typed_energy is null or typed_energy not between 0 and 'Infinity'::double precision
        or typed_energy = 'Infinity'::double precision then 'invalid_energy'
    when typed_temp is null or typed_temp not between -100 and 200 then 'invalid_temperature'
    when event_type is null or event_type not in ('heartbeat', 'session_start', 'session_end', 'fault') then 'invalid_event_type'
    when status is null or status not in ('idle', 'charging', 'faulted') then 'invalid_status'
end as reason
from typed
