/*
    Staging model for the race schedule (calendar).

    Reads from raw.race_schedule, which is loaded by the Python extractor
    (extract/extract_schedule.py) from the Jolpica {season}/races endpoint.

    Provides the calendar of scheduled race dates.  Used downstream by the
    staleness detector to distinguish "nothing should have happened yet"
    from "a race happened and its results never arrived."
*/

with

source as (
    select * from {{ source('raw', 'race_schedule') }}
),

staged as (
    select
        -- surrogate key
        md5(concat_ws('-', season, round))  as schedule_key,

        -- dimensions (explicit casts for contract clarity)
        cast(season as integer)    as season,
        cast(round as integer)     as round,
        race_name,

        -- measures
        cast(race_date as date)    as race_date

    from source
)

select * from staged
