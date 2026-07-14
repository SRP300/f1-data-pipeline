"""
Story module: notable DNF.

Finds the most noteworthy retirement, disqualification, or accident of the race.
A front-runner or championship contender going out is a story; a backmarker's
retirement usually isn't — so the score is weighted by how strong a position the
driver was in.

Design (per project architecture):
    - SQL owns JUDGMENT.  The query keeps only non-finishing outcomes
      (DISQUALIFIED / ACCIDENT / RETIRED) and scores each by prominence: how far
      up the grid they started and how high they sit in the championship.  A
      disqualification edges an otherwise-equal retirement (it's more
      newsworthy).  The single top-scoring driver is returned.
    - Python owns EXPRESSION.  This module branches phrasing on the finish
      status and renders the facts into a recap line, choosing among a small
      pool per status that varies by round (deterministic — a given round always
      reads the same way).
"""

import random
from typing import Any

import duckdb

from story_engine.base import StoryModule, StoryResult

# ---------------------------------------------------------------------------
# SQL — the judgment layer.
#
# Prominence score (judgment lives in SQL):
#     greatest(0, 21 - grid_position)          → started near the front
#   + greatest(0, 21 - championship_position)  → high in the standings
#   + 1.0 if DISQUALIFIED                       → slightly more newsworthy
# Missing grid/championship positions coalesce to 21 (i.e. contribute nothing).
# ---------------------------------------------------------------------------

_QUERY = """
select
    coalesce(d.full_name, m.driver_id) as full_name,
    m.driver_id,
    m.finish_status,
    m.grid_position,
    m.finish_position,
    m.championship_position,

    -- newsworthiness score (judgment lives in SQL): prominence of who went out
    (
        greatest(0, 21 - coalesce(m.grid_position, 21))          -- started up front
        + greatest(0, 21 - coalesce(m.championship_position, 21))  -- high in standings
        + case when m.finish_status = 'DISQUALIFIED' then 1.0 else 0.0 end
    ) as score

from marts.mart_race_changes m
left join staging.stg_drivers d on m.driver_id = d.driver_id
where m.row_type = 'driver'
  and m.season = ?
  and m.round = ?
  and m.finish_status in ('DISQUALIFIED', 'ACCIDENT', 'RETIRED')
order by score desc, m.driver_id
limit 1
"""


# ---------------------------------------------------------------------------
# Python — the expression layer.
# ---------------------------------------------------------------------------

# Phrasing pools, one per finish status.  A pool is chosen by status, then one
# template within it is chosen per round (seeded, so it's reproducible).
# Templates may use: {driver} {dsq_pos} {from_grid}.  {from_grid} is either
# empty or " after starting P<grid>", so it drops out cleanly when unknown.
_DISQUALIFIED_TEMPLATES = [
    "{driver} was disqualified {dsq_pos}{from_grid}.",
    "{driver} lost their result to disqualification{from_grid}.",
]

_ACCIDENT_TEMPLATES = [
    "{driver}'s race ended in an accident{from_grid}.",
    "{driver} was eliminated in a crash{from_grid}.",
]

_RETIRED_TEMPLATES = [
    "{driver} retired from the race{from_grid}.",
    "{driver} was forced to retire{from_grid}.",
]

_TEMPLATES_BY_STATUS = {
    "DISQUALIFIED": _DISQUALIFIED_TEMPLATES,
    "ACCIDENT": _ACCIDENT_TEMPLATES,
    "RETIRED": _RETIRED_TEMPLATES,
}


class NotableDNFModule(StoryModule):
    """The most newsworthy non-finish (DSQ / accident / retirement) of the race."""

    name = "notable_dnf"

    def run(
        self, con: duckdb.DuckDBPyConnection, season: int, round: int
    ) -> StoryResult:
        """Find the most prominent DNF and render it as a recap line."""
        cursor = con.execute(_QUERY, [season, round])
        row = cursor.fetchone()
        if row is None:
            # Everyone was classified this round — no DNF/DSQ/accident.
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

        Phrasing branches on ``finish_status``; within a status, the phrasing is
        chosen from a pool seeded by *round* so a race always reads the same way.
        """
        grid = record["grid_position"]
        finish = record["finish_position"]

        # Optional drama: only mention the grid slot when it's a real start.
        from_grid = f" after starting P{grid}" if grid not in (None, 0) else ""
        # DSQ line references the position lost; fall back gracefully if absent.
        dsq_pos = f"from P{finish}" if finish is not None else "from the race"

        context = {
            "driver": record["full_name"],
            "from_grid": from_grid,
            "dsq_pos": dsq_pos,
        }

        pool = _TEMPLATES_BY_STATUS[record["finish_status"]]
        template = random.Random(round).choice(pool)
        return template.format(**context)
