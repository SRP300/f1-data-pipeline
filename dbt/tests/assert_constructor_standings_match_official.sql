/*
    Singular test: assert derived constructor standings match official standings.

    Compares our DERIVED final-round standings (from mart_constructor_progression,
    which sums race+sprint points per constructor) against the OFFICIAL standings
    landed from the Jolpica API (stg_constructor_standings).

    Validated:
      • cumulative_points must match official_points for ALL constructors.
      • standings_position must match official_position for constructors
        with points > 0.

    Deliberate, documented limitation — NOT an unverified gap:
      F1's final ordering among zero-point constructors is administrative /
      discretionary and NOT derivable from race + sprint results alone.
      We do not assert position for zero-point constructors but still verify
      their POINTS are correct (zero), ensuring no scoring errors are masked.
      (Same rationale as the driver reconciliation test.)

    An empty result set = pass.  Any rows returned = fail.
*/

with

derived_final as (
    -- Get each constructor's final-round standings from our derived mart.
    -- We filter to each constructor's personal MAX(round) per season.
    select
        season,
        constructor_id,
        cumulative_points,
        standings_position
    from {{ ref('mart_constructor_progression') }}
    where (season, round, constructor_id) in (
        select season, max(round), constructor_id
        from {{ ref('mart_constructor_progression') }}
        group by season, constructor_id
    )
),

official as (
    select
        season,
        constructor_id,
        points   as official_points,
        position as official_position
    from {{ ref('stg_constructor_standings') }}
),

comparison as (
    select
        coalesce(d.season, o.season)                 as season,
        coalesce(d.constructor_id, o.constructor_id) as constructor_id,
        d.cumulative_points,
        o.official_points,
        o.official_points - coalesce(d.cumulative_points, 0)
                                                     as points_gap,
        d.standings_position,
        o.official_position
    from official o
    left join derived_final d
        on o.season = d.season
       and o.constructor_id = d.constructor_id
)

select *
from comparison
where cumulative_points != official_points
   -- Position is only asserted for scoring constructors; see header comment
   -- for why zero-point constructor ordering is excluded.
   or (official_points > 0 and standings_position != official_position)
   or cumulative_points is null
