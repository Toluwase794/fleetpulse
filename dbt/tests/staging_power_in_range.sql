select e.event_id
from {{ ref('stg_events') }} e
join {{ ref('dim_station') }} s using (station_id)
where e.power_kw is null or e.power_kw not between 0 and 1.5 * s.rated_kw
