/*
    Staging model for sprint race results.

    Reads from raw.sprint_results, loaded by the Python extractor
    (extract/extract_sprint.py) from the Jolpica {season}/sprint
    endpoint.

    Sprint results have the same envelope as race results
    (RaceTable.Races[].SprintResults[]) but carry fewer fields —
    no status bucketing is needed (status is simply "Finished" or
    "Retired").
*/

with

source as (
    select * from {{ source('raw', 'sprint_results') }}
),

staged as (
    select
        -- surrogate key
        md5(concat_ws('-', season, round, driver_id))  as sprint_key,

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

        -- keep original status for debugging / audit
        status_text

    from source
)

select * from staged
