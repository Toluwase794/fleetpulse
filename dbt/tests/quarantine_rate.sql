with counts as (
    select (select count(*) from {{ ref('quarantine_events') }}) as rejected,
           (select count(*) from {{ ref('classified_events') }}) as total
)
select rejected, total, rejected::numeric / nullif(total, 0) as rate
from counts
where total = 0 or rejected > total * 0.02
