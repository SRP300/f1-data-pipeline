/*
    Mart: constructor championship progression.

    Grain: one row per (season, round, constructor_id).
    Computes cumulative points and a running championship standings position
    after each round.

    Points include BOTH race and sprint results, attributed by the
    constructor_id ON THE RESULT ROW — not a driver's "current" team.
    This means a mid-season driver swap correctly attributes points to
    whichever constructor the driver actually drove for in that round.

    Race points come from fct_race_results (which carries constructor_id
    per result).  Sprint points come from stg_sprint_results (likewise).
    They are combined via UNION ALL + GROUP BY (season, round, constructor_id).

    Ranking uses row_number() with the full FIA countback: cumulative points,
    then most wins, most P2s, most P3s, … down to P15 (GP race finishes
    only — sprint P1 does NOT count as a "win").  This matches the driver
    mart (mart_championship_progression) exactly, substituting constructor_id
    for driver_id.

    This mart should reconcile to the official /constructorStandings
    endpoint; see tests/assert_constructor_standings_match_official.sql.
*/

with

race_points as (
    select
        season,
        round,
        constructor_id,
        points,
        finish_position
    from {{ ref('fct_race_results') }}
),

sprint_points as (
    select
        season,
        round,
        constructor_id,
        points,
        cast(null as integer)  as finish_position
    from {{ ref('stg_sprint_results') }}
),

combined as (
    -- Union then aggregate: a constructor may have multiple drivers
    -- scoring in the same round (race + sprint, or two drivers).
    select
        season,
        round,
        constructor_id,
        sum(points)  as points
    from (
        select season, round, constructor_id, points
        from race_points
        union all
        select season, round, constructor_id, points
        from sprint_points
    )
    group by season, round, constructor_id
),

race_finish_counts as (
    -- Per-round finish-position counts for FIA countback (GP races only).
    -- A constructor's count = sum across all its drivers in that round.
    select
        season,
        round,
        constructor_id,
        sum(case when finish_position = 1  then 1 else 0 end)  as p1_this_round,
        sum(case when finish_position = 2  then 1 else 0 end)  as p2_this_round,
        sum(case when finish_position = 3  then 1 else 0 end)  as p3_this_round,
        sum(case when finish_position = 4  then 1 else 0 end)  as p4_this_round,
        sum(case when finish_position = 5  then 1 else 0 end)  as p5_this_round,
        sum(case when finish_position = 6  then 1 else 0 end)  as p6_this_round,
        sum(case when finish_position = 7  then 1 else 0 end)  as p7_this_round,
        sum(case when finish_position = 8  then 1 else 0 end)  as p8_this_round,
        sum(case when finish_position = 9  then 1 else 0 end)  as p9_this_round,
        sum(case when finish_position = 10 then 1 else 0 end)  as p10_this_round,
        sum(case when finish_position = 11 then 1 else 0 end)  as p11_this_round,
        sum(case when finish_position = 12 then 1 else 0 end)  as p12_this_round,
        sum(case when finish_position = 13 then 1 else 0 end)  as p13_this_round,
        sum(case when finish_position = 14 then 1 else 0 end)  as p14_this_round,
        sum(case when finish_position = 15 then 1 else 0 end)  as p15_this_round
    from race_points
    group by season, round, constructor_id
),

per_round as (
    select
        c.season,
        c.round,
        c.constructor_id,
        c.points,
        coalesce(f.p1_this_round,  0)  as p1_this_round,
        coalesce(f.p2_this_round,  0)  as p2_this_round,
        coalesce(f.p3_this_round,  0)  as p3_this_round,
        coalesce(f.p4_this_round,  0)  as p4_this_round,
        coalesce(f.p5_this_round,  0)  as p5_this_round,
        coalesce(f.p6_this_round,  0)  as p6_this_round,
        coalesce(f.p7_this_round,  0)  as p7_this_round,
        coalesce(f.p8_this_round,  0)  as p8_this_round,
        coalesce(f.p9_this_round,  0)  as p9_this_round,
        coalesce(f.p10_this_round, 0)  as p10_this_round,
        coalesce(f.p11_this_round, 0)  as p11_this_round,
        coalesce(f.p12_this_round, 0)  as p12_this_round,
        coalesce(f.p13_this_round, 0)  as p13_this_round,
        coalesce(f.p14_this_round, 0)  as p14_this_round,
        coalesce(f.p15_this_round, 0)  as p15_this_round
    from combined c
    left join race_finish_counts f
        on c.season = f.season
       and c.round = f.round
       and c.constructor_id = f.constructor_id
),

cumulative as (
    select
        season,
        round,
        constructor_id,

        points                                              as points_this_round,

        sum(points) over (
            partition by season, constructor_id
            order by round
        )                                                   as cumulative_points,

        sum(p1_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as wins_to_date,
        sum(p2_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p2,
        sum(p3_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p3,
        sum(p4_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p4,
        sum(p5_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p5,
        sum(p6_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p6,
        sum(p7_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p7,
        sum(p8_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p8,
        sum(p9_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p9,
        sum(p10_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p10,
        sum(p11_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p11,
        sum(p12_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p12,
        sum(p13_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p13,
        sum(p14_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p14,
        sum(p15_this_round) over (
            partition by season, constructor_id order by round
        )                                                   as p15

    from per_round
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
        md5(concat_ws('-', season, round, constructor_id))  as progression_key,

        season,
        round,
        constructor_id,
        points_this_round,
        cumulative_points,
        wins_to_date,
        standings_position

    from ranked
)

select * from final
