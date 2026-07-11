/*
    Staging model for race results.

    Reads from the raw.race_results table loaded by the Python extractor.
    Applies type-casting, renames, a surrogate key, and collapses the
    upstream status_text into five stable finish_status buckets.
*/

with

source as (
    select * from {{ source('raw', 'race_results') }}
),

staged as (
    select
        -- surrogate key
        md5(concat_ws('-', season, round, driver_id))  as result_key,

        -- dimensions (explicit casts for contract clarity)
        cast(season as integer)   as season,
        cast(round as integer)    as round,
        driver_id,
        constructor_id,
        race_name,
        circuit_id,
        race_date,

        -- measures
        cast(grid as integer)       as grid,
        cast(position as integer)   as finish_position,
        cast(points as double)      as points,

        -- status bucketing (resolves unstable upstream status text)
        case
            when status_text = 'Finished'                           then 'FINISHED'
            when status_text ilike '%Lap%'                          then 'LAPPED'
            when status_text = 'Disqualified'                       then 'DISQUALIFIED'
            when status_text in ('Accident', 'Collision', 'Spun off') then 'ACCIDENT'
            else 'RETIRED'
        end as finish_status,

        -- keep original for debugging / audit
        status_text

    from source
)

select * from staged
