select event_id, station_id, event_ts, event_type, power_kw, energy_kwh, temp_c,
    status, error_code, observed_ts, batch_id, ingested_at, reason, vehicle_request_kw, site_limit_kw
from {{ ref('classified_events') }}
where reason is not null
