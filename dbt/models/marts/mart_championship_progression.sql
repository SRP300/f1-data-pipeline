/*
    Mart: championship progression.

    Grain: one row per (season, round, driver_id).
    Cumulative points and the running championship standings position after
    each round.

    Rows represent actual participation (driver competed in the race or sprint
    for that round).  The ranking itself lives in mart_driver_standings, which
    also ranks the drivers who missed the round: without them, everyone below
    an absent driver would be placed too high.
*/

with

standings as (
    select * from {{ ref('mart_driver_standings') }}
),

final as (
    select
        standing_key    as progression_key,

        season,
        round,
        driver_id,
        race_name,
        race_date,
        points_this_round,
        cumulative_points,
        wins_to_date,
        standings_position

    from standings
    where took_part
)

select * from final
