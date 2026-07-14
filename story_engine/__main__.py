"""
Command-line entry point for the story engine.

Runs the recap modules for a single race and prints the assembled recap to
stdout.  With --post, it also delivers the recap to Discord via webhook.

Usage:
    python3 -m story_engine --round 2
    python3 -m story_engine --season 2025 --round 5 --db data/f1.duckdb
    python3 -m story_engine --round 2 --all      # every fired story, not just top 3
    python3 -m story_engine --round 2 --post     # also post to Discord (opt-in)
"""

import argparse
import logging
import sys

from story_engine.assembler import build_recap, render_recap_text
from story_engine.base import StoryModule
from story_engine.db import get_connection
from story_engine.discord import (
    build_embed,
    load_webhook_url,
    parts_from_recap,
    post_recap,
)
from story_engine.furniture import get_podium, get_standings_snapshot
from story_engine.modules.championship_mover import ChampionshipMoverModule
from story_engine.modules.constructor_battle import ConstructorBattleModule
from story_engine.modules.gap_watch import GapWatchModule
from story_engine.modules.notable_dnf import NotableDNFModule
from story_engine.modules.race_day_climber import RaceDayClimberModule
from story_engine.modules.teammate_h2h import TeammateH2HModule


def get_modules() -> list[StoryModule]:
    """Return the v1 story-module roster (shared by the CLI and the detector)."""
    return [
        ChampionshipMoverModule(),
        RaceDayClimberModule(),
        NotableDNFModule(),
        ConstructorBattleModule(),
        GapWatchModule(),
        TeammateH2HModule(),
    ]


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
    parser.add_argument(
        "--post",
        action="store_true",
        help="Post the recap to Discord via webhook (needs DISCORD_WEBHOOK_URL).",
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

    modules = get_modules()

    # Fail fast on a missing secret BEFORE doing any work: a clear message, no
    # traceback, and no wasted DB queries.
    webhook_url = None
    if args.post:
        webhook_url = load_webhook_url()
        if not webhook_url:
            print(
                "error: DISCORD_WEBHOOK_URL is not set. Set it in the environment "
                "or a .env file at the project root before using --post.",
                file=sys.stderr,
            )
            sys.exit(1)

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

    if args.post:
        _post_to_discord(webhook_url, podium, results, footer, args)
        return

    # The podium header and standings footer always frame the recap; the story
    # lines in the middle are skipped when nothing fired (e.g. round 1).
    sections = [section for section in (podium, stories, footer) if section]
    if sections:
        print("\n\n".join(sections))
    else:
        print(f"No data for {args.season} round {args.round}.")


def _post_to_discord(webhook_url, podium, results, footer, args) -> None:
    """Build the recap embed and post it to Discord, exiting with a status code."""
    story_texts = [result.text for result in results if result.text]
    if not (podium or story_texts or footer):
        print(f"No data for {args.season} round {args.round}; nothing to post.")
        sys.exit(0)

    parts = parts_from_recap(podium, story_texts, footer)
    embed = build_embed(parts)
    if post_recap(webhook_url, embed):
        print("Recap posted to Discord.")
        sys.exit(0)

    print("Failed to post recap to Discord (see logs above).", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
