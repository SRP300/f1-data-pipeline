/*
    Singular test: assert derived championship standings match official standings.

    Compares our DERIVED final-round standings (from mart_championship_progression,
    which sums race-result points) against the OFFICIAL standings landed from the
    Jolpica API (stg_driver_standings).

    This test is EXPECTED TO FAIL until sprint points are incorporated into the
    derived standings (Phase 2 sprint task).  The points_gap column surfaces
    each driver's sprint-points total — i.e. the exact shortfall that adding
    sprint results will close.

    An empty result set = pass.  Any rows returned = fail.
*/

with

derived_final as (
    -- Get each driver's final-round standings from our derived mart.
    -- We filter to each driver's personal MAX(round) per season.
    -- REASONING: Official year-end standings represent each driver's cumulative
    -- points AS OF the final round. For a driver who exited mid-season, their
    -- cumulative total is flat after their last race (they scored nothing since).
    -- Therefore, their last available mart row exactly equals their year-end total.
    -- We are safely comparing their carried-forward final total to the official standings.
    select
        season,
        driver_id,
        cumulative_points,
        standings_position
    from {{ ref('mart_championship_progression') }}
    where (season, round, driver_id) in (
        select season, max(round), driver_id
        from {{ ref('mart_championship_progression') }}
        group by season, driver_id
    )
),

official as (
    select
        season,
        driver_id,
        points   as official_points,
        position as official_position
    from {{ ref('stg_driver_standings') }}
),

comparison as (
    select
        coalesce(d.season, o.season)       as season,
        coalesce(d.driver_id, o.driver_id) as driver_id,
        d.cumulative_points,
        o.official_points,
        o.official_points - coalesce(d.cumulative_points, 0)
                                           as points_gap,
        d.standings_position,
        o.official_position
    from official o
    left join derived_final d
        on o.season = d.season
       and o.driver_id = d.driver_id
)

select *
from comparison
where cumulative_points != official_points
   or standings_position != official_position
   or cumulative_points is null
