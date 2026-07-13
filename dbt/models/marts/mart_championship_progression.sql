/*
    Mart: championship progression.

    Grain: one row per (season, round, driver_id).
    Computes cumulative points and a running championship standings position
    after each round.

    Points include BOTH race and sprint results. Sprint points are folded
    in via UNION ALL + GROUP BY so that a driver who scores in only one of
    race/sprint for a given round is handled correctly (coalesce to 0).

    A "dense spine" cross-join ensures drivers who miss rounds still carry
    their standings forward to the end of the season.

    This mart exactly reconciles to the official /driverStandings endpoint;
    see tests/assert_derived_standings_match_official.sql.

    Tiebreak is cumulative points, then wins (GP wins only), then full
    FIA countback (most 2nd places, 3rd places, etc.) to perfectly match
    official ties.
*/

with

race_points as (
    select
        season,
        round,
        driver_id,
        race_name,
        race_date,
        points,
        finish_position
    from {{ ref('fct_race_results') }}
),

sprint_points as (
    select
        season,
        round,
        driver_id,
        cast(null as varchar)  as race_name,
        cast(null as date)     as race_date,
        points,
        cast(null as integer)  as finish_position
    from {{ ref('stg_sprint_results') }}
),

combined as (
    -- Union then aggregate: a driver may have race + sprint in the same
    -- round, or only one of the two.
    select
        season,
        round,
        driver_id,
        max(race_name)         as race_name,
        max(race_date)         as race_date,
        sum(points)            as points,
        max(finish_position)   as finish_position
    from (
        select * from race_points
        union all
        select * from sprint_points
    )
    group by season, round, driver_id
),

-- DENSE SPINE: ensure every driver has a row for every round they or anyone else raced in that season
driver_seasons as (
    select distinct season, driver_id from combined
),
season_rounds as (
    select distinct season, round, race_name, race_date from combined
),
spine as (
    select
        sr.season,
        sr.round,
        ds.driver_id,
        sr.race_name,
        sr.race_date
    from season_rounds sr
    join driver_seasons ds on sr.season = ds.season
),

combined_dense as (
    select
        s.season,
        s.round,
        s.driver_id,
        s.race_name,
        s.race_date,
        coalesce(c.points, 0) as points_this_round,
        c.finish_position
    from spine s
    left join combined c
        on s.season = c.season
       and s.round = c.round
       and s.driver_id = c.driver_id
),

cumulative as (
    select
        season,
        round,
        driver_id,
        race_name,
        race_date,

        points_this_round,

        sum(points_this_round) over (
            partition by season, driver_id
            order by round
        )                                                   as cumulative_points,

        sum(case when finish_position = 1 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as wins_to_date,
        sum(case when finish_position = 2 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p2,
        sum(case when finish_position = 3 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p3,
        sum(case when finish_position = 4 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p4,
        sum(case when finish_position = 5 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p5,
        sum(case when finish_position = 6 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p6,
        sum(case when finish_position = 7 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p7,
        sum(case when finish_position = 8 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p8,
        sum(case when finish_position = 9 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p9,
        sum(case when finish_position = 10 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p10,
        sum(case when finish_position = 11 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p11,
        sum(case when finish_position = 12 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p12,
        sum(case when finish_position = 13 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p13,
        sum(case when finish_position = 14 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p14,
        sum(case when finish_position = 15 then 1 else 0 end) over (
            partition by season, driver_id order by round
        )                                                   as p15

    from combined_dense
),

ranked as (
    select
        *,
        -- Use row_number with full FIA countback to ensure exact match with official standings
        row_number() over (
            partition by season, round
            order by 
                cumulative_points desc, 
                wins_to_date desc,
                p2 desc, p3 desc, p4 desc, p5 desc, 
                p6 desc, p7 desc, p8 desc, p9 desc, 
                p10 desc, p11 desc, p12 desc, p13 desc, 
                p14 desc, p15 desc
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
        points_this_round,
        cumulative_points,
        wins_to_date,
        standings_position

    from ranked
)

select * from final

