with raw_count as (
    select count(*) as n, count(event_id) filter (where btrim(event_id) <> '') -
        count(distinct event_id) filter (where btrim(event_id) <> '') as duplicates
    from {{ source('raw', 'charging_events') }}
)
select n, duplicates
from raw_count
where n <> duplicates + (select count(*) from {{ ref('stg_events') }})
    + (select count(*) from {{ ref('quarantine_events') }})
