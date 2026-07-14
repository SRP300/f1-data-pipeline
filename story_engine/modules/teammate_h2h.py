"""
Story module: teammate head-to-head.

A SEASON-long tally (not a single-race event): within each constructor, which
driver has finished ahead of the other more often in races up to and including
this round.

Design (per project architecture):
    - SQL owns JUDGMENT.  A self-join of ``fct_race_results`` within the same
      (constructor, round) pairs up the two drivers who BOTH raced that round and
      records who finished ahead (lower finish_position wins; a classified finish
      beats a DNF; both DNF = no winner).  These are tallied across the season,
      then scored: CLOSENESS is the primary signal (a tight battle is drama, a
      blowout is expected), weighted by the pairing's championship profile so a
      close fight between front-runners outranks one between backmarkers.  The
      query returns nothing when even the best pairing is dull (lopsided and/or
      low-profile) — graceful silence, like the other modules.
    - Python owns EXPRESSION.  Names come from the driver dimension, the team
      slug is prettified, and phrasing (leads vs level) varies by round.

Mid-season swaps: a constructor may field >2 drivers across a season.  Every
qualifying pair is tallied, but we report ONE pair per constructor — the two
drivers with the most shared races (the representative teammate battle).
"""

import random
from typing import Any

import duckdb

from story_engine.base import StoryModule, StoryResult

# ---------------------------------------------------------------------------
# SQL — the judgment layer.
#
# Closeness (primary): greatest(0, 5 - abs(a_wins - b_wins)) — 5 when tied,
# decaying to 0 once the drivers are >= 5 races apart.  Profile weight: the
# pairing's combined championship prominence scales the score (x1..x3).  Only
# fire when the best pairing clears a modest score bar (score >= 6.0).
# ---------------------------------------------------------------------------

_QUERY = """
with results as (
    -- every race result for the season up to (and including) the target round
    select round, driver_id, constructor_id, finish_position
    from marts.fct_race_results
    where season = ?
      and round <= ?
),

pairs as (
    -- one row per (constructor, round) where BOTH drivers of a pair raced
    select
        a.constructor_id,
        a.driver_id       as driver_a,
        b.driver_id       as driver_b,
        a.finish_position as fin_a,
        b.finish_position as fin_b
    from results a
    join results b
      on a.constructor_id = b.constructor_id
     and a.round = b.round
     and a.driver_id < b.driver_id   -- unordered, distinct pair
),

tally as (
    select
        constructor_id,
        driver_a,
        driver_b,
        count(*) as shared_races,
        -- a classified finish beats a DNF; both DNF = no winner
        sum(case when fin_a is not null and (fin_b is null or fin_a < fin_b)
                 then 1 else 0 end) as a_wins,
        sum(case when fin_b is not null and (fin_a is null or fin_b < fin_a)
                 then 1 else 0 end) as b_wins
    from pairs
    group by constructor_id, driver_a, driver_b
),

standings as (
    select driver_id, standings_position
    from marts.mart_championship_progression
    where season = ?
      and round = ?
),

scored as (
    -- CLOSENESS is the primary signal (a tight battle is drama; a blowout is
    -- boring/expected), WEIGHTED by championship profile (front-runners matter).
    select
        t.*,
        (
            greatest(0, 5 - abs(t.a_wins - t.b_wins))               -- closeness: 5 (tied) .. 0 (>=5 apart)
            * (1.0 + (
                  greatest(0, 21 - coalesce(sa.standings_position, 21))
                + greatest(0, 21 - coalesce(sb.standings_position, 21))
              ) / 20.0)                                             -- profile weight (strength 0..40 -> x1..x3)
        ) as score
    from tally t
    left join standings sa on t.driver_a = sa.driver_id
    left join standings sb on t.driver_b = sb.driver_id
),

ranked as (
    -- keep the representative pair per constructor: most shared races
    select
        *,
        row_number() over (
            partition by constructor_id
            order by shared_races desc, score desc, driver_a, driver_b
        ) as rn
    from scored
)

select
    r.constructor_id,
    r.driver_a,
    r.driver_b,
    r.a_wins,
    r.b_wins,
    r.shared_races,
    coalesce(da.full_name, r.driver_a) as name_a,
    coalesce(db.full_name, r.driver_b) as name_b,
    r.score
from ranked r
left join staging.stg_drivers da on r.driver_a = da.driver_id
left join staging.stg_drivers db on r.driver_b = db.driver_id
where r.rn = 1
  and r.shared_races >= 1
  and r.score >= 6.0   -- stay silent unless genuinely noteworthy (tunable)
order by r.score desc, r.constructor_id
limit 1
"""


# ---------------------------------------------------------------------------
# Python — the expression layer.
# ---------------------------------------------------------------------------

# Duplicated from constructor_battle.py for now (see that module's note); a
# shared helper (story_engine/formatting.py) is a sensible later refactor.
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

# Phrasing pools; one template chosen per round (seeded).
# Leads templates use {leader} {trailer} {x} {y} {team}; tied templates use
# {leader} {trailer} {x} {team} (x == y).
_LEADS_TEMPLATES = [
    "{leader} leads the teammate battle at {team} {x}-{y} over {trailer}.",
    "At {team}, {leader} has the upper hand over {trailer} in races this season, {x}-{y}.",
]

_TIED_TEMPLATES = [
    "{leader} and {trailer} are level {x}-{x} at {team} this season.",
    "The {team} teammate battle is dead even, {x}-{x} between {leader} and {trailer}.",
]


def _team_name(constructor_id: str) -> str:
    """Prettify a constructor_id slug into a display name."""
    return _CONSTRUCTOR_NAMES.get(
        constructor_id, constructor_id.replace("_", " ").title()
    )


class TeammateH2HModule(StoryModule):
    """The most newsworthy season-long teammate head-to-head so far."""

    name = "teammate_h2h"

    def run(
        self, con: duckdb.DuckDBPyConnection, season: int, round: int
    ) -> StoryResult:
        """Tally teammate H2H across the season and render the best battle."""
        cursor = con.execute(_QUERY, [season, round, season, round])
        row = cursor.fetchone()
        if row is None:
            # No genuinely noteworthy teammate battle (lopsided / low-profile).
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
        """Turn the H2H tally into a single recap line.

        The driver with more wins is the "leader"; a level tally uses the tied
        pool.  Phrasing is chosen from a pool seeded by *round*.
        """
        a_wins = int(record["a_wins"])
        b_wins = int(record["b_wins"])
        team = _team_name(record["constructor_id"])

        if a_wins == b_wins:
            context = {
                "leader": record["name_a"],
                "trailer": record["name_b"],
                "x": a_wins,
                "team": team,
            }
            pool = _TIED_TEMPLATES
        else:
            if a_wins > b_wins:
                leader, trailer, x, y = record["name_a"], record["name_b"], a_wins, b_wins
            else:
                leader, trailer, x, y = record["name_b"], record["name_a"], b_wins, a_wins
            context = {
                "leader": leader,
                "trailer": trailer,
                "x": x,
                "y": y,
                "team": team,
            }
            pool = _LEADS_TEMPLATES

        template = random.Random(round).choice(pool)
        return template.format(**context)
