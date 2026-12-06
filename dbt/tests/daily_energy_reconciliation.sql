with totals as (
    select (select coalesce(sum(energy_kwh), 0) from {{ ref('fct_station_daily') }}) as mart_energy,
           (select coalesce(sum(energy_kwh), 0) from {{ ref('stg_events') }}
            where event_type = 'session_end') as staging_energy
)
select * from totals
where abs(mart_energy - staging_energy) > greatest(0.000001, staging_energy * 0.000000001)
