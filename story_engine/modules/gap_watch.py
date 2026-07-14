"""
Story module: gap watch.

Reports the state of the DRIVERS' title fight at the very top — the leader, the
margin to second place, and whether that margin tightened or widened this round.

Design (per project architecture):
    - SQL owns JUDGMENT.  The second-placed driver's row carries both the current
      margin to the leader (``gap_to_leader``) and how it changed this round
      (``gap_to_leader_delta``, positive = the gap closed / the fight tightened).
      The score is the size of that change, and the query only returns a row when
      the gap actually moved enough to be worth mentioning — so an early season
      with no prior gap, or a round where the margin barely moved, stays silent.
    - Python owns EXPRESSION.  Phrasing branches on whether the fight tightened or
      widened, and varies by round (deterministic).

Note: the margin-change signal is the current P2 driver's own gap trajectory
(``gap_to_leader_delta``); this equals the true P1-vs-P2 margin change whenever
the second-placed driver is the same as last round (the usual case in a fight).
"""

import random
from typing import Any

import duckdb

from story_engine.base import StoryModule, StoryResult

# ---------------------------------------------------------------------------
# SQL — the judgment layer.
#
# Pull the top-two driver rows, then key off P2: its gap_to_leader is the title
# margin and its gap_to_leader_delta is the change (positive = tightened).  The
# score is the magnitude of the change; we only fire when it moved >= 3 points.
# ---------------------------------------------------------------------------

_QUERY = """
with title_rows as (
    select
        r.championship_position,
        r.gap_to_leader,
        r.gap_to_leader_delta,
        coalesce(d.full_name, r.driver_id) as full_name
    from marts.mart_race_changes r
    left join staging.stg_drivers d on r.driver_id = d.driver_id
    where r.row_type = 'driver'
      and r.season = ?
      and r.round = ?
      and r.championship_position in (1, 2)
)

select
    (select full_name from title_rows where championship_position = 1) as leader_name,
    p2.full_name                as second_name,
    p2.gap_to_leader            as margin,
    p2.gap_to_leader_delta      as gap_delta,
    abs(p2.gap_to_leader_delta) as score
from title_rows p2
where p2.championship_position = 2
  and p2.gap_to_leader_delta is not null   -- excludes round 1 (no prior gap yet)
  and abs(p2.gap_to_leader_delta) >= 3.0   -- only when the gap actually moved (tunable)
"""


# ---------------------------------------------------------------------------
# Python — the expression layer.
# ---------------------------------------------------------------------------

# Phrasing pools by direction; one template chosen per round (seeded).
# Templates may use any of: {leader} {second} {n}.
_TIGHTENED_TEMPLATES = [
    "The title fight tightened — {leader} now leads {second} by just {n} points.",
    "{leader} leads the championship by {n} points from {second}, the gap shrinking.",
]

_WIDENED_TEMPLATES = [
    "{leader} stretched the championship lead to {n} points over {second}.",
    "{leader} leads {second} by {n} points, the gap growing.",
]


def _format_points(points: float | int | None) -> str:
    """Render a points value without a trailing ``.0`` (half points allowed)."""
    if points is None:
        return "0"
    if float(points).is_integer():
        return str(int(points))
    return f"{points:g}"


class GapWatchModule(StoryModule):
    """The state of the drivers' title fight (leader's margin and its swing)."""

    name = "gap_watch"

    def run(
        self, con: duckdb.DuckDBPyConnection, season: int, round: int
    ) -> StoryResult:
        """Report the title-fight margin when it moved meaningfully this round."""
        cursor = con.execute(_QUERY, [season, round])
        row = cursor.fetchone()
        if row is None:
            # Too early, or the gap barely moved — nothing to say.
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
        """Turn the title-fight facts into a single recap line.

        Positive ``gap_delta`` means the gap closed (fight tightened); negative
        means it widened.  Phrasing is chosen from a pool seeded by *round*.
        """
        context = {
            "leader": record["leader_name"],
            "second": record["second_name"],
            "n": _format_points(record["margin"]),
        }

        if record["gap_delta"] > 0:
            pool = _TIGHTENED_TEMPLATES
        else:
            pool = _WIDENED_TEMPLATES

        template = random.Random(round).choice(pool)
        return template.format(**context)
