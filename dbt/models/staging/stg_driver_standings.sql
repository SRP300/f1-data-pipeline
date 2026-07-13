/*
    Staging model for official driver championship standings.

    Reads from raw.driver_standings, which is loaded by the Python
    extractor (extract/extract_standings.py) from the Jolpica
    {season}/driverStandings endpoint.

    These are the FIA-authoritative standings, NOT derived from race
    results.  For a full-season query, the API returns end-of-season
    standings only (e.g. round = 24 for 2025).  They are used
    downstream as a reconciliation check against our own derived
    standings in mart_championship_progression.
*/

with

source as (
    select * from {{ source('raw', 'driver_standings') }}
),

staged as (
    select
        -- surrogate key
        md5(concat_ws('-', season, round, driver_id))  as standing_key,

        -- dimensions (explicit casts for contract clarity)
        cast(season as integer)    as season,
        cast(round as integer)     as round,
        driver_id,
        constructor_id,

        -- measures
        cast(position as integer)  as position,
        position_text,
        cast(points as double)     as points,
        cast(wins as integer)      as wins

    from source
)

select * from staged
