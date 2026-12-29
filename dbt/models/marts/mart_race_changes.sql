/*
    Mart: race changes — the standings-diff engine.

    Grain: one row per (season, round, entity) where entity is either a
    driver or a constructor, discriminated by the row_type column:

        row_type = 'driver'      → grain is (season, round, driver_id)
        row_type = 'constructor' → grain is (season, round, constructor_id)

    This table holds RAW COMPUTED DELTAS only — numeric position changes,
    gap movements, points scored.  Narrative phrasing / story generation
    lives in a separate presentation layer downstream.

    Columns not applicable to a row_type are NULL.  Specifically:
      - grid_position, finish_position, positions_gained_on_track,
        finish_status are NULL on constructor rows (not meaningful).
      - driver_id is NULL on constructor rows.
      - constructor_id is populated on BOTH row types: on driver rows it
        comes from fct_race_results (per-round attribution, handles
        mid-season driver swaps); on constructor rows it is the entity key.

    Delta sign conventions:
      - position_delta:      positive = moved UP in the championship
      - gap_to_leader_delta: positive = CLOSED the gap to P1
      - positions_gained_on_track: positive = gained places during the race

    Round-1 rows (a driver's or constructor's first appearance in the
    season) have NULL deltas by nature — there is no prior round to
    compare against.  points_scored_this_round is the exception: for
    the first appearance it equals cumulative_points (i.e. all points
    came from that round).

    A driver who missed a round has no row for it, but still counts in it:
    deltas are taken over mart_driver_standings, which ranks absent drivers
    too, and the rows for missed rounds are dropped at the end.  So "previous"
    always means the round before, not the driver's last race.
*/

with

-- =========================================================================
-- DRIVER ROWS
-- =========================================================================

driver_base as (
    select
        season,
        round,
        driver_id,
        took_part,
        cumulative_points,
        standings_position,

        -- LAG values for delta computation
        lag(standings_position) over (
            partition by season, driver_id order by round
        )  as prev_standings_position,

        lag(cumulative_points) over (
            partition by season, driver_id order by round
        )  as prev_cumulative_points,

        -- Leader's cumulative points this round (for gap computation)
        max(cumulative_points) over (
            partition by season, round
        )  as leader_points_this_round

    from {{ ref('mart_driver_standings') }}
),

driver_deltas as (
    select
        season,
        round,
        driver_id,
        took_part,

        standings_position                          as championship_position,
        prev_standings_position                     as prev_championship_position,

        -- positive = climbed
        case
            when prev_standings_position is not null
                then prev_standings_position - standings_position
        end                                         as position_delta,

        -- points scored: first appearance = cumulative (no prior)
        cumulative_points
            - coalesce(prev_cumulative_points, 0)   as points_scored_this_round,

        cumulative_points,

        leader_points_this_round
            - cumulative_points                     as gap_to_leader,

        lag(leader_points_this_round - cumulative_points) over (
            partition by season, driver_id order by round
        )                                           as prev_gap_to_leader,

        -- is_new_leader: took P1 this round and wasn't P1 last round
        (standings_position = 1
         and (prev_standings_position is null
              or prev_standings_position != 1))     as is_new_leader

    from driver_base
),

driver_with_gap_delta as (
    select
        *,
        -- positive = closed the gap
        case
            when prev_gap_to_leader is not null
                then prev_gap_to_leader - gap_to_leader
        end                                         as gap_to_leader_delta
    from driver_deltas
),

driver_with_race as (
    -- Join race-day fields from fct_race_results (GP race, not sprint)
    select
        d.*,
        r.constructor_id,
        r.grid_position,
        r.finish_position,
        case
            when r.grid_position > 0 and r.finish_position is not null
                then r.grid_position - r.finish_position
        end                                         as positions_gained_on_track,
        r.finish_status
    from driver_with_gap_delta d
    left join {{ ref('fct_race_results') }} r
        on d.season = r.season
       and d.round = r.round
       and d.driver_id = r.driver_id
),

driver_rows as (
    select
        md5(concat_ws('-', 'driver', season, round, driver_id))
                                                    as change_key,
        'driver'                                    as row_type,
        season,
        round,
        driver_id,
        constructor_id,
        championship_position,
        prev_championship_position,
        position_delta,
        points_scored_this_round,
        cumulative_points,
        gap_to_leader,
        prev_gap_to_leader,
        gap_to_leader_delta,
        is_new_leader,
        grid_position,
        finish_position,
        positions_gained_on_track,
        finish_status
    from driver_with_race
    where took_part
),

-- =========================================================================
-- CONSTRUCTOR ROWS
-- =========================================================================

constructor_base as (
    select
        season,
        round,
        constructor_id,
        cumulative_points,
        standings_position,

        lag(standings_position) over (
            partition by season, constructor_id order by round
        )  as prev_standings_position,

        lag(cumulative_points) over (
            partition by season, constructor_id order by round
        )  as prev_cumulative_points,

        max(cumulative_points) over (
            partition by season, round
        )  as leader_points_this_round

    from {{ ref('mart_constructor_progression') }}
),

constructor_deltas as (
    select
        season,
        round,
        constructor_id,

        standings_position                          as championship_position,
        prev_standings_position                     as prev_championship_position,

        case
            when prev_standings_position is not null
                then prev_standings_position - standings_position
        end                                         as position_delta,

        cumulative_points
            - coalesce(prev_cumulative_points, 0)   as points_scored_this_round,

        cumulative_points,

        leader_points_this_round
            - cumulative_points                     as gap_to_leader,

        lag(leader_points_this_round - cumulative_points) over (
            partition by season, constructor_id order by round
        )                                           as prev_gap_to_leader,

        (standings_position = 1
         and (prev_standings_position is null
              or prev_standings_position != 1))     as is_new_leader

    from constructor_base
),

constructor_with_gap_delta as (
    select
        *,
        case
            when prev_gap_to_leader is not null
                then prev_gap_to_leader - gap_to_leader
        end                                         as gap_to_leader_delta
    from constructor_deltas
),

constructor_rows as (
    select
        md5(concat_ws('-', 'constructor', season, round, constructor_id))
                                                    as change_key,
        'constructor'                               as row_type,
        season,
        round,
        cast(null as varchar)                       as driver_id,
        constructor_id,
        championship_position,
        prev_championship_position,
        position_delta,
        points_scored_this_round,
        cumulative_points,
        gap_to_leader,
        prev_gap_to_leader,
        gap_to_leader_delta,
        is_new_leader,
        cast(null as integer)                       as grid_position,
        cast(null as integer)                       as finish_position,
        cast(null as integer)                       as positions_gained_on_track,
        cast(null as varchar)                       as finish_status
    from constructor_with_gap_delta
),

-- =========================================================================
-- UNION
-- =========================================================================

final as (
    select * from driver_rows
    union all
    select * from constructor_rows
)

select * from final
