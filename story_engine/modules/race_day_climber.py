"""
Story module: race-day climber.

Finds the biggest ON-TRACK grid-to-finish gain of the race — pure race-day
drama, independent of championship movement.  A driver who started deep in the
field and carved their way forward is the story here.

Design (per project architecture):
    - SQL owns JUDGMENT.  The query keeps only drivers who actually gained
      places on track (``positions_gained_on_track`` present and > 0) and scores
      each by the size of that gain, returning the single biggest climber.  A
      driver who lost or held position is not a climber and is filtered out.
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
# The size of the on-track gain IS the newsworthiness — a bigger climb is a
# bigger story, so the score is simply positions_gained_on_track.
# ---------------------------------------------------------------------------

_QUERY = """
select
    coalesce(d.full_name, m.driver_id) as full_name,
    m.driver_id,
    m.grid_position,
    m.finish_position,
    m.positions_gained_on_track,

    -- newsworthiness score (judgment lives in SQL): size of the on-track gain
    cast(m.positions_gained_on_track as double) as score

from marts.mart_race_changes m
left join staging.stg_drivers d on m.driver_id = d.driver_id
where m.row_type = 'driver'
  and m.season = ?
  and m.round = ?
  -- only genuine on-track gains; NULL means DNF/unclassified/pit-lane start
  and m.positions_gained_on_track is not null
  and m.positions_gained_on_track > 0
order by score desc, m.driver_id
limit 1
"""


# ---------------------------------------------------------------------------
# Python — the expression layer.
# ---------------------------------------------------------------------------

# Phrasing pool.  One is chosen per round (seeded, so it's reproducible).
# Every template may use any of: {driver} {grid} {finish} {n} {places}.
_CLIMBER_TEMPLATES = [
    "{driver} charged from P{grid} to P{finish}, gaining {n} {places}.",
    "{driver} carved through the field from P{grid} to P{finish}.",
    "{driver} climbed {n} {places} on track, from P{grid} to P{finish}.",
]


class RaceDayClimberModule(StoryModule):
    """The biggest on-track grid-to-finish gain of the race."""

    name = "race_day_climber"

    def run(
        self, con: duckdb.DuckDBPyConnection, season: int, round: int
    ) -> StoryResult:
        """Find the biggest on-track climber and render it as a recap line."""
        cursor = con.execute(_QUERY, [season, round])
        row = cursor.fetchone()
        if row is None:
            # Nobody gained places on track this round.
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
        n = int(record["positions_gained_on_track"])
        context = {
            "driver": record["full_name"],
            "grid": int(record["grid_position"]),
            "finish": int(record["finish_position"]),
            "n": n,
            "places": "place" if n == 1 else "places",
        }

        template = random.Random(round).choice(_CLIMBER_TEMPLATES)
        return template.format(**context)
