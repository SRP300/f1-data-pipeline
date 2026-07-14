"""
Command-line entry point for the story engine.

Runs the recap modules for a single race and prints the assembled recap to
stdout.  Discord posting is a later phase — this only prints.

Usage:
    python3 -m story_engine --round 2
    python3 -m story_engine --season 2025 --round 5 --db data/f1.duckdb
    python3 -m story_engine --round 2 --all      # every fired story, not just top 3
"""

import argparse
import logging

from story_engine.assembler import build_recap, render_recap_text
from story_engine.db import get_connection
from story_engine.furniture import get_podium, get_standings_snapshot
from story_engine.modules.championship_mover import ChampionshipMoverModule
from story_engine.modules.constructor_battle import ConstructorBattleModule
from story_engine.modules.gap_watch import GapWatchModule
from story_engine.modules.notable_dnf import NotableDNFModule
from story_engine.modules.race_day_climber import RaceDayClimberModule
from story_engine.modules.teammate_h2h import TeammateH2HModule


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Generate an F1 race recap from the DuckDB warehouse.",
    )
    parser.add_argument(
        "--season",
        type=int,
        default=2025,
        help="Season year (default: 2025).",
    )
    parser.add_argument(
        "--round",
        type=int,
        required=True,
        help="Round number within the season.",
    )
    parser.add_argument(
        "--db",
        type=str,
        default="data/f1.duckdb",
        help="Path to the DuckDB file (default: data/f1.duckdb).",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Print every fired story, not just the top 3.",
    )
    return parser.parse_args()


def main() -> None:
    """Open the warehouse read-only, build the recap, and print it."""
    args = parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    # v1 module roster — grows as later story modules land.
    modules = [
        ChampionshipMoverModule(),
        RaceDayClimberModule(),
        NotableDNFModule(),
        ConstructorBattleModule(),
        GapWatchModule(),
        TeammateH2HModule(),
    ]

    con = get_connection(args.db)
    try:
        podium = get_podium(con, args.season, args.round)

        if args.all:
            # Each module yields at most one result, so len(modules) is an exact
            # upper bound — effectively "no cap" while reusing the same path.
            results = build_recap(
                con, args.season, args.round, modules, top_n=len(modules)
            )
        else:
            results = build_recap(con, args.season, args.round, modules)
        stories = render_recap_text(results)

        footer = get_standings_snapshot(con, args.season, args.round)
    finally:
        con.close()

    # The podium header and standings footer always frame the recap; the story
    # lines in the middle are skipped when nothing fired (e.g. round 1).
    sections = [section for section in (podium, stories, footer) if section]
    if sections:
        print("\n\n".join(sections))
    else:
        print(f"No data for {args.season} round {args.round}.")


if __name__ == "__main__":
    main()
