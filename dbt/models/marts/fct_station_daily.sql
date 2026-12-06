select station_id, (event_ts at time zone 'UTC')::date as date,
    coalesce(sum(energy_kwh) filter (where event_type = 'session_end'), 0) as energy_kwh,
    count(*) filter (where event_type = 'session_end') as session_count,
    count(*) filter (where event_type = 'fault') as fault_count
from {{ ref('stg_events') }}
group by 1, 2
