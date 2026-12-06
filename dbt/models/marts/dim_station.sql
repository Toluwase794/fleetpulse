{{ config(indexes=[{'columns': ['station_id'], 'unique': true}]) }}
select station_id, station_type, rated_kw, site from {{ source('raw', 'stations') }}
