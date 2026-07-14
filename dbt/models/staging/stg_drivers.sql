/*
    Staging dimension: one row per driver, with a display name.

    Driver names are NOT in the typed columns of raw.race_results — they live
    in the raw_result JSON blob the Python extractor preserved.  We extract them
    here (a staging concern, mirroring stg_race_results reading the same source)
    so downstream marts and the story engine can join on driver_id and render
    real names instead of slugs.

    Grain: one row per driver_id.  A driver appears across many result rows with
    an identical name, so we collapse with GROUP BY + min() for a deterministic
    single row.  driver_code ('$.Driver.code', e.g. 'NOR') is pulled too — it is
    absent for some historical drivers, hence nullable.
*/

with

source as (
    select * from {{ source('raw', 'race_results') }}
),

extracted as (
    select
        driver_id,
        json_extract_string(raw_result, '$.Driver.givenName')   as given_name,
        json_extract_string(raw_result, '$.Driver.familyName')  as family_name,
        json_extract_string(raw_result, '$.Driver.code')        as driver_code
    from source
),

drivers as (
    select
        driver_id,
        min(concat_ws(' ', given_name, family_name))  as full_name,
        min(driver_code)                              as driver_code
    from extracted
    group by driver_id
)

select * from drivers
