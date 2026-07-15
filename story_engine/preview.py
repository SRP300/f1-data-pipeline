"""
Weekend Preview module — post session times to Discord ~3 days before a race.

Uses its own state key `last_previewed_round` to ensure we only post once per
race. Timezones are rendered locally via ZoneInfo("America/New_York").
"""

import argparse
import datetime
import logging
import sys
from zoneinfo import ZoneInfo

import duckdb

from story_engine.db import get_connection
from story_engine.detector import (
    DEFAULT_DB_PATH,
    DEFAULT_SEASON,
    DEFAULT_STATE_PATH,
    load_state,
    save_state,
)
from story_engine.discord import F1_RED, load_webhook_url, post_recap
from story_engine.furniture import get_standings_snapshot

logger = logging.getLogger(__name__)

PREVIEW_DAYS_AHEAD = 3
LOCAL_TZ = ZoneInfo("America/New_York")

_PREVIEW_QUERY = """
select
    round,
    race_name,
    fp1_datetime,
    fp2_datetime,
    fp3_datetime,
    sprint_qualifying_datetime,
    sprint_datetime,
    qualifying_datetime,
    race_datetime
from staging.stg_race_schedule
where season = ?
  and race_date >= current_date
  and race_date <= current_date + ?
  and round > ?
order by round
limit 1
"""


def _format_time(dt_val: datetime.datetime | None) -> str | None:
    """Convert a UTC datetime to local timezone and format it nicely."""
    if not dt_val:
        return None
    # Ensure it's timezone-aware UTC, then convert
    if dt_val.tzinfo is None:
        dt_val = dt_val.replace(tzinfo=datetime.timezone.utc)
    local_dt = dt_val.astimezone(LOCAL_TZ)
    # e.g., "Fri Jul 17, 7:30 AM"
    return local_dt.strftime("%a %b %d, %I:%M %p").replace(" 0", " ")


def check_and_post_preview(
    con: duckdb.DuckDBPyConnection,
    season: int,
    state_path: str,
    webhook_url: str | None,
    dry_run: bool = False,
) -> int:
    """
    Check if a race is within PREVIEW_DAYS_AHEAD and hasn't been previewed yet.
    If so, post a weekend preview to Discord.

    Returns exit code 0 on success/no-op, 1 on failure.
    """
    state = load_state(state_path, season)
    last_previewed_round = int(state.get("last_previewed_round", -1))

    try:
        row = con.execute(
            _PREVIEW_QUERY, [season, PREVIEW_DAYS_AHEAD, last_previewed_round]
        ).fetchone()
    except duckdb.CatalogException:
        logger.debug("stg_race_schedule not available; skipping preview.")
        return 0

    if not row:
        logger.info(
            "No upcoming races within %d days (last_previewed_round=%d).",
            PREVIEW_DAYS_AHEAD,
            last_previewed_round,
        )
        return 0

    (
        round_num,
        race_name,
        fp1_dt,
        fp2_dt,
        fp3_dt,
        sq_dt,
        sprint_dt,
        quali_dt,
        race_dt,
    ) = row

    # Build the schedule lines in chronological order
    schedule_lines = []
    
    if fp1 := _format_time(fp1_dt):
        schedule_lines.append(f"**FP1:** {fp1}")
        
    if sq := _format_time(sq_dt):
        schedule_lines.append(f"**Sprint Quali:** {sq}")
    elif fp2 := _format_time(fp2_dt):
        schedule_lines.append(f"**FP2:** {fp2}")
        
    if sprint := _format_time(sprint_dt):
        schedule_lines.append(f"**Sprint:** {sprint}")
    elif fp3 := _format_time(fp3_dt):
        schedule_lines.append(f"**FP3:** {fp3}")
        
    if quali := _format_time(quali_dt):
        schedule_lines.append(f"**Qualifying:** {quali}")
        
    if race := _format_time(race_dt):
        schedule_lines.append(f"**Race:** {race}")

    description = "\n".join(schedule_lines)
    
    embed = {
        "title": f"🗓️ Weekend Preview: {race_name}",
        "color": F1_RED,
        "description": description,
    }

    # Add standings footer if available
    last_posted_round = int(state.get("last_posted_round", -1))
    if last_posted_round > 0:
        standings = get_standings_snapshot(con, season, last_posted_round)
        if standings:
            # Strip prefix just like the recap embed does
            prefix = "Championship: "
            val = standings[len(prefix):] if standings.startswith(prefix) else standings
            embed["fields"] = [
                {"name": "Championship", "value": val, "inline": False}
            ]

    if dry_run:
        logger.info(
            "Would post preview for %s (round %d). Exiting (dry run).",
            race_name,
            round_num,
        )
        return 0

    if not webhook_url:
        logger.error("No Discord webhook URL configured; cannot post preview.")
        return 1

    success = post_recap(webhook_url, embed)
    if not success:
        return 1

    logger.info("Posted preview for %s (round %d).", race_name, round_num)
    
    # Update state
    state["last_previewed_round"] = round_num
    save_state(state_path, state)
    
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Post F1 weekend preview.")
    parser.add_argument(
        "--season",
        type=int,
        default=DEFAULT_SEASON,
        help="Season to preview (default: 2025)",
    )
    parser.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help=f"Path to DuckDB database (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--state",
        default=DEFAULT_STATE_PATH,
        help=f"Path to state JSON file (default: {DEFAULT_STATE_PATH})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Check and print what would happen without posting or writing state.",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    webhook_url = load_webhook_url()
    if not webhook_url and not args.dry_run:
        logger.error("DISCORD_WEBHOOK_URL not set.")
        sys.exit(1)

    con = get_connection(args.db)
    try:
        exit_code = check_and_post_preview(
            con,
            args.season,
            args.state,
            webhook_url,
            dry_run=args.dry_run,
        )
    finally:
        con.close()

    sys.exit(exit_code)


if __name__ == "__main__":
    main()
