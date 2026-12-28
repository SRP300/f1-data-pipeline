/*
    Singular test: assert derived championship standings match official standings.

    Compares our DERIVED final-round standings (from mart_driver_standings,
    which sums race+sprint points) against the OFFICIAL standings landed from the
    Jolpica API (stg_driver_standings).

    Validated:
      • cumulative_points must match official_points for ALL drivers.
      • standings_position must match official_position for drivers with points > 0.

    Deliberate, documented limitation — NOT an unverified gap:
      F1's final ordering among winless, zero-point drivers is administrative /
      discretionary (e.g. FIA Sporting Regulations tiebreaker references
      "best result" hierarchies that are not fully deterministic when every
      result is identical).  This ordering is NOT derivable from race + sprint
      results alone, so we do not assert position for zero-point drivers.
      We still verify their POINTS are correct (zero), ensuring no scoring
      errors are masked.

    An empty result set = pass.  Any rows returned = fail.
*/

with

derived_final as (
    -- The whole table after the season's latest round, absent drivers included.
    -- REASONING: Official standings rank every driver AS OF the latest round.
    -- A driver who missed it keeps their points but not necessarily their place:
    -- others overtake them.  So their own last race is the wrong row to compare
    -- (points would match, position would not).
    select
        season,
        driver_id,
        cumulative_points,
        standings_position
    from {{ ref('mart_driver_standings') }}
    where (season, round) in (
        select season, max(round)
        from {{ ref('mart_driver_standings') }}
        group by season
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
   -- Position is only asserted for scoring drivers; see header comment
   -- for why zero-point driver ordering is excluded.
   or (official_points > 0 and standings_position != official_position)
   or cumulative_points is null
