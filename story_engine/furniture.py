"""
Recap furniture — the fixed header and footer that frame every recap.

Unlike story modules (which fire *conditionally* on newsworthiness), the podium
and the championship snapshot appear for EVERY race.  They are therefore plain
functions, not :class:`~story_engine.base.StoryModule` subclasses — deliberately
kept out of the fired/score machinery so nobody has to treat "always shown"
furniture as a "story".

Both read the driver dimension (``staging.stg_drivers``) via a LEFT JOIN with a
``coalesce(full_name, driver_id)`` fallback, so names render as e.g. "Lando
Norris" while a (hypothetical) missing name never drops a row.
"""

import logging

import duckdb

logger = logging.getLogger(__name__)

# Podium medals keyed by finishing position.
_MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}

_PODIUM_QUERY = """
select
    r.finish_position,
    r.race_name,
    coalesce(d.full_name, r.driver_id) as full_name
from marts.fct_race_results r
left join staging.stg_drivers d on r.driver_id = d.driver_id
where r.season = ?
  and r.round = ?
  and r.finish_position in (1, 2, 3)
order by r.finish_position
"""

_STANDINGS_QUERY = """
select
    p.standings_position,
    p.cumulative_points,
    coalesce(d.full_name, p.driver_id) as full_name
from marts.mart_championship_progression p
left join staging.stg_drivers d on p.driver_id = d.driver_id
where p.season = ?
  and p.round = ?
order by p.standings_position
limit 5
"""


def _format_points(points: float | int | None) -> str:
    """Render a points value without a trailing ``.0`` (half points allowed)."""
    if points is None:
        return "0"
    if float(points).is_integer():
        return str(int(points))
    return f"{points:g}"


def get_podium(con: duckdb.DuckDBPyConnection, season: int, round: int) -> str:
    """Build the podium header line for a race.

    Args:
        con: Read-only DuckDB connection.
        season: Championship year.
        round: Round number within the season.

    Returns:
        A two-line header, e.g.::

            🏁 Bahrain Grand Prix, Round 1
            🥇 Lando Norris 🥈 Oscar Piastri 🥉 Max Verstappen

        Empty string if the race has no recorded top-3 finishers.
    """
    rows = con.execute(_PODIUM_QUERY, [season, round]).fetchall()
    if not rows:
        logger.warning("No podium found for %d round %d.", season, round)
        return ""

    race_name = rows[0][1]
    podium = " ".join(
        f"{_MEDALS[position]} {full_name}"
        for position, _race_name, full_name in rows
        if position in _MEDALS
    )
    return f"🏁 {race_name}, Round {round}\n{podium}"


def get_standings_snapshot(
    con: duckdb.DuckDBPyConnection, season: int, round: int
) -> str:
    """Build the championship standings footer (top 5) after a race.

    Args:
        con: Read-only DuckDB connection.
        season: Championship year.
        round: Round number within the season.

    Returns:
        A compact one-line snapshot, e.g.::

            Championship: 1. Lando Norris 25  2. Max Verstappen 18  ...

        Empty string if there are no standings for the round.
    """
    rows = con.execute(_STANDINGS_QUERY, [season, round]).fetchall()
    if not rows:
        logger.warning("No standings found for %d round %d.", season, round)
        return ""

    parts = [
        f"{position}. {full_name} {_format_points(points)}"
        for position, points, full_name in rows
    ]
    return "Championship: " + "  ".join(parts)
