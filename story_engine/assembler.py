"""
Recap assembler — orchestrates a set of story modules into an ordered recap.

Responsibilities:
    - Run every module with FAILURE ISOLATION: one module raising must never
      sink the whole recap.  A crash is logged and treated as "no story".
    - Keep only the modules that fired, rank them by newsworthiness score, and
      return the top N.
    - Render the winning lines into a plain-text recap.
"""

import logging

import duckdb

from story_engine.base import StoryModule, StoryResult

logger = logging.getLogger(__name__)

DEFAULT_TOP_N = 3


def build_recap(
    con: duckdb.DuckDBPyConnection,
    season: int,
    round: int,
    modules: list[StoryModule],
    top_n: int = DEFAULT_TOP_N,
) -> list[StoryResult]:
    """Run all modules and return the top-N fired stories, best first.

    Each module runs inside its own ``try``/``except`` so a single broken
    module is logged and skipped rather than crashing the recap.

    Args:
        con: Read-only DuckDB connection.
        season: Championship year.
        round: Round number within the season.
        modules: Story modules to evaluate.
        top_n: Maximum number of stories to keep.

    Returns:
        Fired :class:`StoryResult` objects, sorted by descending score and
        truncated to *top_n*.
    """
    fired: list[StoryResult] = []

    for module in modules:
        module_name = getattr(module, "name", module.__class__.__name__)
        try:
            result = module.run(con, season, round)
        except Exception:
            # Failure isolation: a broken module is skipped, never fatal.
            logger.exception("Story module %r failed; skipping.", module_name)
            continue

        if result.fired:
            fired.append(result)

    fired.sort(key=lambda r: r.score, reverse=True)
    return fired[:top_n]


def render_recap_text(results: list[StoryResult]) -> str:
    """Join fired results into a simple multi-line recap string.

    Args:
        results: Story results, assumed already filtered/ranked by
            :func:`build_recap`.

    Returns:
        One line per result, in the given order; empty string if there are none.
    """
    return "\n".join(result.text for result in results if result.text)
