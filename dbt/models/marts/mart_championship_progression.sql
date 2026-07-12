/*
    Mart: championship progression.

    Grain: one row per (season, round, driver_id).
    Computes cumulative points and a running championship standings position
    after each round.

    NOTE: points are RACE points only.  Phase 2 will add sprint-race points
    once the /sprint endpoint is integrated.  Tiebreak is cumulative points
    then wins (simplified countback); full FIA countback logic is deferred.
*/

with

race_results as (
    select * from {{ ref('fct_race_results') }}
),

cumulative as (
    select
        season,
        round,
        driver_id,
        race_name,
        race_date,

        points                                              as points_this_race,

        sum(points) over (
            partition by season, driver_id
            order by round
        )                                                   as cumulative_points,

        sum(
            case when finish_position = 1 then 1 else 0 end
        ) over (
            partition by season, driver_id
            order by round
        )                                                   as wins_to_date

    from race_results
),

ranked as (
    select
        *,

        rank() over (
            partition by season, round
            order by cumulative_points desc, wins_to_date desc
        )                                                   as standings_position

    from cumulative
),

final as (
    select
        md5(concat_ws('-', season, round, driver_id))       as progression_key,

        season,
        round,
        driver_id,
        race_name,
        race_date,
        points_this_race,
        cumulative_points,
        wins_to_date,
        standings_position

    from ranked
)

select * from final
