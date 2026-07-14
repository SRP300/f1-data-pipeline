"""
Story module: championship mover.

Finds the single most newsworthy championship *mover* among the drivers for a
given race — the driver whose standings position changed in the most
headline-worthy way.

Design (per project architecture):
    - SQL owns JUDGMENT.  The query scores each driver's move and returns the
      single top-scoring one.  The score rewards:
          * a large absolute change in championship position,
          * taking over the championship lead (``is_new_leader``),
          * reaching a season-best position (equalling or bettering the best
            standings position that driver has held so far this season).
      A driver who did not move (``position_delta`` is 0 or NULL) is never
      newsworthy and is filtered out in SQL.
    - Python owns EXPRESSION.  This module renders the winning facts into a
      recap line, choosing among a small pool of phrasings that varies by round
      (deterministic — a given round always reads the same way).
"""

import random
from typing import Any

import duckdb

from story_engine.base import StoryModule, StoryResult

# ---------------------------------------------------------------------------
# SQL — the judgment layer.
#
# Newsworthiness weights are inline (single source of truth in SQL):
#     2.0 per position changed  +  8.0 for taking P1  +  3.0 for a season best.
# "Season best" = this round's position equals the minimum standings position
# the driver has held across all rounds so far this season.
# ---------------------------------------------------------------------------

_QUERY = """
with driver_history as (
    -- every driver row for this season up to (and including) the target round
    select *
    from marts.mart_race_changes
    where row_type = 'driver'
      and season = ?
      and round <= ?
),

season_best as (
    -- best (lowest-numbered) standings position each driver has held so far
    select
        driver_id,
        min(championship_position) as best_position_so_far
    from driver_history
    group by driver_id
),

this_round as (
    select *
    from driver_history
    where round = ?
),

scored as (
    select
        coalesce(dd.full_name, t.driver_id)                 as full_name,
        t.driver_id,
        t.championship_position,
        t.prev_championship_position,
        t.position_delta,
        t.points_scored_this_round,
        t.is_new_leader,
        (t.championship_position = sb.best_position_so_far) as is_season_best,

        -- newsworthiness score (judgment lives in SQL)
        (
            2.0 * abs(t.position_delta)                              -- size of the move
            + case when t.is_new_leader then 8.0 else 0.0 end        -- took over P1
            + case when t.championship_position = sb.best_position_so_far
                   then 3.0 else 0.0 end                             -- season-best position
        ) as score

    from this_round t
    join season_best sb on t.driver_id = sb.driver_id
    left join staging.stg_drivers dd on t.driver_id = dd.driver_id

    -- a driver who didn't move is never newsworthy
    where t.position_delta is not null
      and t.position_delta <> 0
)

select
    full_name,
    driver_id,
    championship_position,
    prev_championship_position,
    position_delta,
    points_scored_this_round,
    is_new_leader,
    is_season_best,
    score
from scored
order by score desc, abs(position_delta) desc, driver_id
limit 1
"""


# ---------------------------------------------------------------------------
# Python — the expression layer.
# ---------------------------------------------------------------------------

# Phrasing pools.  One is chosen per round (seeded, so it's reproducible).
# Every template may use any of: {driver} {pos} {prev} {delta} {spots} {pts}.
_CLIMBED_TEMPLATES = [
    "{driver} climbed {delta} {spots} to P{pos} after scoring {pts} points.",
    "{driver} surged from P{prev} to P{pos} in the standings, banking {pts} points.",
    "{driver} moved up to P{pos} in the championship on the back of {pts} points.",
]

_DROPPED_TEMPLATES = [
    "{driver} slipped {delta} {spots} to P{pos} in the championship.",
    "{driver} fell from P{prev} to P{pos} in the standings this round.",
    "{driver} dropped back to P{pos}, losing {delta} {spots} in the title race.",
]

_NEW_LEADER_TEMPLATES = [
    "{driver} takes over the championship lead after scoring {pts} points.",
    "{driver} is the new championship leader, moving up to P1 with {pts} points.",
]


def _format_points(points: float | int | None) -> str:
    """Render a points value without a trailing ``.0``.

    F1 has awarded half points (shortened races), so a plain ``int()`` cast
    would be wrong; this keeps ``12.0`` → ``"12"`` but ``12.5`` → ``"12.5"``.
    """
    if points is None:
        return "0"
    if float(points).is_integer():
        return str(int(points))
    return f"{points:g}"


class ChampionshipMoverModule(StoryModule):
    """The most newsworthy championship position change of the round."""

    name = "championship_mover"

    def run(
        self, con: duckdb.DuckDBPyConnection, season: int, round: int
    ) -> StoryResult:
        """Find the top championship mover and render it as a recap line."""
        cursor = con.execute(_QUERY, [season, round, round])
        row = cursor.fetchone()
        if row is None:
            # Nobody moved meaningfully this round.
            return self._no_story()

        record = dict(zip((col[0] for col in cursor.description), row))
        text = self._render(record, round)

        return StoryResult(
            fired=True,
            score=float(record["score"]),
            text=text,
            module_name=self.name,
        )

    @staticmethod
    def _render(record: dict[str, Any], round: int) -> str:
        """Turn the winning fact row into a single recap line.

        Phrasing is chosen from a pool seeded by *round*, so the same race
        always renders identically while different rounds vary.
        """
        delta = abs(int(record["position_delta"]))
        context = {
            "driver": record["full_name"],
            "pos": int(record["championship_position"]),
            "prev": int(record["prev_championship_position"]),
            "delta": delta,
            "spots": "spot" if delta == 1 else "spots",
            "pts": _format_points(record["points_scored_this_round"]),
        }

        if record["is_new_leader"]:
            pool = _NEW_LEADER_TEMPLATES
        elif record["position_delta"] > 0:
            pool = _CLIMBED_TEMPLATES
        else:
            pool = _DROPPED_TEMPLATES

        template = random.Random(round).choice(pool)
        return template.format(**context)
