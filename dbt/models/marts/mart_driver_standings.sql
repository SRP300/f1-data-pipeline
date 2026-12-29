/*
    Mart: driver championship standings after every round.

    Grain: one row per (season, round, driver_id) for EVERY driver who has
    taken part in the season so far, whether or not they raced that round.

    Why this exists: a driver who misses a race keeps their points and their
    place in the championship.  Ranking only the drivers who took part in a
    round drops the absent driver and moves everyone below them up a place.
    That happened for real in 2026: Hadjar missed rounds 12-14 while eighth in
    the championship, and Ocon, 17th at season's end, last raced in round 18.

    So standings are ranked here, over a season-to-date spine (each driver
    from their first appearance onwards).  Rows for a missed round carry
    took_part = false and zero points for the round.  They are standings, not
    results: mart_championship_progression filters them out, so its grain is
    still actual participation.

    Points include BOTH race and sprint results. Sprint points are folded
    in via UNION ALL + GROUP BY so that a driver who scores in only one of
    race/sprint for a given round is handled correctly (coalesce to 0).

    Tiebreak is cumulative points, then wins (GP wins only), then full
    FIA countback (most 2nd places, 3rd places, etc.) to perfectly match
    official ties.

    The latest round reconciles to the official /driverStandings endpoint;
    see tests/assert_derived_standings_match_official.sql.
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

debuts as (
    select
        season,
        driver_id,
        min(round)  as first_round
    from combined
    group by season, driver_id
),

rounds as (
    select distinct season, round
    from combined
),

season_to_date as (
    -- Every driver from their first appearance onwards.  A missed round scores
    -- nothing, and its NULL finish_position never counts in the countback.
    select
        r.season,
        r.round,
        d.driver_id,
        c.race_name,
        c.race_date,
        coalesce(c.points, 0)    as points,
        c.finish_position,
        c.driver_id is not null  as took_part
    from debuts d
    join rounds r
        on r.season = d.season
       and r.round >= d.first_round
    left join combined c
        on c.season = r.season
       and c.round = r.round
       and c.driver_id = d.driver_id
),

cumulative as (
    select
        season,
        round,
        driver_id,
        race_name,
        race_date,
        took_part,

        points                                              as points_this_round,

        sum(points) over (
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

    from season_to_date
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
        md5(concat_ws('-', season, round, driver_id))       as standing_key,

        season,
        round,
        driver_id,
        race_name,
        race_date,
        took_part,
        points_this_round,
        cumulative_points,
        wins_to_date,
        standings_position

    from ranked
)

select * from final
