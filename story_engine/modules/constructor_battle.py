"""
Story module: constructor battle.

Finds the single most newsworthy CONSTRUCTOR championship development of the
round — a team changing position, seizing the lead, or swinging the gap to the
constructors' leader.

Design (per project architecture):
    - SQL owns JUDGMENT.  The query scans the constructor rows of
      ``mart_race_changes`` and scores each by how much it moved: a change in
      championship position, taking the lead, and a swing in the gap to the
      leader.  A team that neither moved nor had a notable gap swing is filtered
      out, so nothing fires on a quiet round (round 1 has NULL deltas → excluded).
    - Python owns EXPRESSION.  Constructors have no name dimension, so the
      ``constructor_id`` slug is prettified here; phrasing branches on what
      happened and varies by round (deterministic).
"""

import random
from typing import Any

import duckdb

from story_engine.base import StoryModule, StoryResult

# ---------------------------------------------------------------------------
# SQL — the judgment layer.
#
# Newsworthiness weights are inline (single source of truth in SQL):
#     3.0 per position changed  +  10.0 for taking the lead
#   + 0.25 per point of gap swing.
# A team only qualifies if it actually moved position OR had a notable (>= 10pt)
# swing in its gap to the constructors' leader.
# ---------------------------------------------------------------------------

_QUERY = """
select
    constructor_id,
    championship_position,
    prev_championship_position,
    position_delta,
    points_scored_this_round,
    gap_to_leader,
    gap_to_leader_delta,
    is_new_leader,

    -- newsworthiness score (judgment lives in SQL)
    (
        3.0 * abs(coalesce(position_delta, 0))              -- changed championship position
        + case when is_new_leader then 10.0 else 0.0 end    -- took the constructors' lead
        + 0.25 * abs(coalesce(gap_to_leader_delta, 0))      -- gap swing to the leader
    ) as score

from marts.mart_race_changes
where row_type = 'constructor'
  and season = ?
  and round = ?
  -- a team that neither moved nor had a notable gap swing is not a story
  and (
        (position_delta is not null and position_delta <> 0)
        or abs(coalesce(gap_to_leader_delta, 0)) >= 10.0    -- notable gap swing (tunable)
      )
order by score desc, abs(coalesce(position_delta, 0)) desc, constructor_id
limit 1
"""


# ---------------------------------------------------------------------------
# Python — the expression layer.
# ---------------------------------------------------------------------------

# There is no constructor dimension table, so map the known 2025 constructor_id
# slugs to display names, falling back to a title-cased slug for anything else.
# NOTE: this dict is duplicated in teammate_h2h.py for now; a shared helper
# (e.g. story_engine/formatting.py) is a sensible later refactor.
_CONSTRUCTOR_NAMES = {
    "mclaren": "McLaren",
    "mercedes": "Mercedes",
    "red_bull": "Red Bull",
    "ferrari": "Ferrari",
    "williams": "Williams",
    "rb": "RB",
    "aston_martin": "Aston Martin",
    "haas": "Haas",
    "sauber": "Sauber",
    "alpine": "Alpine",
}

# Phrasing pools, chosen by what happened, then one template per round (seeded).
# Templates may use any of: {team} {pos} {n} {pts}.
_NEW_LEADER_TEMPLATES = [
    "{team} took over the constructors' championship lead.",
    "{team} are the new constructors' championship leaders.",
]

_CLIMBED_TEMPLATES = [
    "{team} moved up to P{pos} in the constructors' championship.",
    "{team} climbed to P{pos} in the constructors' standings, scoring {pts} points.",
]

_DROPPED_TEMPLATES = [
    "{team} slipped to P{pos} in the constructors' championship.",
    "{team} dropped to P{pos} in the constructors' standings this round.",
]

_GAP_CLOSED_TEMPLATES = [
    "{team} closed to within {n} points of the constructors' lead.",
    "{team} cut the gap to the constructors' leader to {n} points.",
]

_GAP_WIDENED_TEMPLATES = [
    "{team} fell further back, now {n} points off the constructors' lead.",
    "{team} saw the gap to the constructors' lead grow to {n} points.",
]


def _team_name(constructor_id: str) -> str:
    """Prettify a constructor_id slug into a display name."""
    return _CONSTRUCTOR_NAMES.get(
        constructor_id, constructor_id.replace("_", " ").title()
    )


def _format_points(points: float | int | None) -> str:
    """Render a points value without a trailing ``.0`` (half points allowed)."""
    if points is None:
        return "0"
    if float(points).is_integer():
        return str(int(points))
    return f"{points:g}"


class ConstructorBattleModule(StoryModule):
    """The most newsworthy constructor championship development of the round."""

    name = "constructor_battle"

    def run(
        self, con: duckdb.DuckDBPyConnection, season: int, round: int
    ) -> StoryResult:
        """Find the top constructor development and render it as a recap line."""
        cursor = con.execute(_QUERY, [season, round])
        row = cursor.fetchone()
        if row is None:
            # No constructor moved or swung its gap notably this round.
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

        Phrasing branches on what happened (lead > position move > gap swing);
        within a branch the phrasing is chosen from a pool seeded by *round*.
        """
        position_delta = record["position_delta"]
        context = {
            "team": _team_name(record["constructor_id"]),
            "pos": int(record["championship_position"]),
            "n": _format_points(record["gap_to_leader"]),
            "pts": _format_points(record["points_scored_this_round"]),
        }

        if record["is_new_leader"]:
            pool = _NEW_LEADER_TEMPLATES
        elif position_delta is not None and position_delta > 0:
            pool = _CLIMBED_TEMPLATES
        elif position_delta is not None and position_delta < 0:
            pool = _DROPPED_TEMPLATES
        else:
            # Position unchanged (or NULL) — a notable gap swing fired this row.
            gap_delta = record["gap_to_leader_delta"] or 0  # positive = closed
            pool = _GAP_CLOSED_TEMPLATES if gap_delta > 0 else _GAP_WIDENED_TEMPLATES

        template = random.Random(round).choice(pool)
        return template.format(**context)
