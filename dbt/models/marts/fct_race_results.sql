/*
    Fact table: race results at grain (season, round, driver_id).

    Reads from the staged race results and adds derived measures
    useful for downstream analysis (championship progression, etc.).
*/

with

staged as (
    select * from {{ ref('stg_race_results') }}
),

final as (
    select
        result_key,

        -- grain
        season,
        round,
        driver_id,

        -- dimensions
        race_name,
        race_date,
        circuit_id,
        constructor_id,

        -- position measures
        grid            as grid_position,
        finish_position,
        points,
        finish_status,

        -- derived flags
        finish_status in ('FINISHED', 'LAPPED')     as is_classified,
        points > 0                                    as is_points_finish,

        -- positions gained (grid 0 = pit-lane start → no sensible delta)
        case
            when grid > 0 and finish_position is not null
                then grid - finish_position
            else null
        end as positions_gained

    from staged
)

select * from final
