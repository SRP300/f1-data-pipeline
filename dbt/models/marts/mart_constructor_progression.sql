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

    Tiebreak is cumulative points, then race wins (GP wins only — sprint
    P1 does NOT count as a "win" for FIA constructor tiebreaking).  Full
    FIA countback is not pre-built; if reconciliation shows it's needed
    the test will surface the gap and we'll add it then.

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

race_wins as (
    -- Count GP race wins only (sprint P1 does not count).
    -- A race win = one of the constructor's drivers finished P1.
    select
        season,
        round,
        constructor_id,
        sum(case when finish_position = 1 then 1 else 0 end)  as wins_this_round
    from race_points
    group by season, round, constructor_id
),

per_round as (
    select
        c.season,
        c.round,
        c.constructor_id,
        c.points,
        coalesce(w.wins_this_round, 0)  as wins_this_round
    from combined c
    left join race_wins w
        on c.season = w.season
       and c.round = w.round
       and c.constructor_id = w.constructor_id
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

        sum(wins_this_round) over (
            partition by season, constructor_id
            order by round
        )                                                   as wins_to_date

    from per_round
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
