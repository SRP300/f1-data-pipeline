"""
Auto-detector brain — decide when a race round is new, stable, and ready to post.

Assumes the warehouse is already fresh (extract + dbt ran upstream).  Given the
current ``data/f1.duckdb``, this module:

    1. Finds the newest round with results that has not been posted yet.
    2. Waits until that round's results are STABLE (identical fingerprint across
       two consecutive checks — protects against late penalties changing a podium).
    3. Posts the recap to Discord and records the round in ``pipeline_state.json``.

Safe to run repeatedly (idempotent).  A failed Discord post does NOT advance
``last_posted_round``, so the next run retries.

Usage:
    python3 -m story_engine.detector
    python3 -m story_engine.detector --dry-run
    python3 -m story_engine.detector --season 2025 --top 3

``--dry-run`` is a read-only preview: it reads ``pipeline_state.json`` and
reports what the next real run would do, without writing state or posting.
"""

from __future__ import annotations

import datetime

import argparse
import hashlib
import json
import logging
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import duckdb

from story_engine import __main__ as story_main
from story_engine.assembler import build_recap
from story_engine.db import get_connection
from story_engine.discord import (
    build_embed,
    load_webhook_url,
    parts_from_recap,
    post_recap,
)
from story_engine.furniture import get_podium, get_standings_snapshot

logger = logging.getLogger(__name__)

DEFAULT_STATE_PATH = "data/pipeline_state.json"
DEFAULT_DB_PATH = "data/f1.duckdb"
DEFAULT_SEASON = 2025
DEFAULT_TOP_N = 3

# Two consecutive identical fingerprints = stable enough to post.
STABILITY_THRESHOLD = 2

# Jolpica publishes results ~Monday after a Sunday race.  3 days means the
# staleness alert fires Wednesday if results never appeared.
STALENESS_DAYS = 3

# DetectionResult.action values (stable strings for callers/tests).
ACTION_NO_DATA = "no_data"
ACTION_ALREADY_POSTED = "already_posted"
ACTION_PENDING = "pending"
ACTION_RESULTS_CHANGED = "results_changed"
ACTION_AWAITING_STABILITY = "awaiting_stability"
ACTION_WOULD_POST = "would_post"
ACTION_POSTED = "posted"
ACTION_POST_FAILED = "post_failed"
ACTION_STALE = "stale"

_FINGERPRINT_QUERY = """
select driver_id, finish_position, points
from marts.fct_race_results
where season = ? and round = ?
order by driver_id
"""

_LATEST_ROUND_QUERY = """
select max(round)
from marts.fct_race_results
where season = ?
"""

_STALE_ROUND_QUERY = """
select round, race_name, race_date
from staging.stg_race_schedule
where season = ?
  and race_date < current_date - ?
  and round > ?
order by round
limit 1
"""


def _default_state(season: int) -> dict:
    """Return a fresh pipeline-state dict for *season*."""
    return {
        "last_posted_round": -1,
        "last_previewed_round": -1,
        "season": season,
        "pending_round": None,
        "pending_fingerprint": None,
        "pending_seen_count": 0,
    }


def compute_round_fingerprint(
    con: duckdb.DuckDBPyConnection, season: int, round: int
) -> str:
    """Hash the race results for a round — changes when positions/points change.

    Rows are ordered by ``driver_id`` so the digest is deterministic.  A late
    penalty that alters ``finish_position`` or ``points`` produces a new hash.
    """
    rows = con.execute(_FINGERPRINT_QUERY, [season, round]).fetchall()
    parts = [
        f"{driver_id}:{finish_position}:{points}"
        for driver_id, finish_position, points in rows
    ]
    payload = "\n".join(parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def get_latest_available_round(
    con: duckdb.DuckDBPyConnection, season: int
) -> int | None:
    """Return the highest round number with results for *season*, or ``None``."""
    row = con.execute(_LATEST_ROUND_QUERY, [season]).fetchone()
    if row is None or row[0] is None:
        return None
    return int(row[0])


def check_staleness(
    con: duckdb.DuckDBPyConnection,
    season: int,
    last_posted_round: int,
) -> DetectionResult | None:
    """Return an ``ACTION_STALE`` result if a scheduled race is overdue.

    A race is overdue when its ``race_date`` is more than
    :data:`STALENESS_DAYS` in the past and its round has not been posted.
    Returns ``None`` when nothing is stale (including when no schedule data
    exists for the season — e.g. a future season with no calendar yet).
    """
    try:
        row = con.execute(
            _STALE_ROUND_QUERY, [season, STALENESS_DAYS, last_posted_round]
        ).fetchone()
    except duckdb.CatalogException:
        # staging.stg_race_schedule does not exist yet (first run before
        # dbt build).  Not stale — we simply cannot check.
        logger.debug("stg_race_schedule not available; skipping staleness check.")
        return None

    if row is None:
        return None

    stale_round, race_name, race_date = row
    days_ago = (datetime.date.today() - race_date).days
    msg = (
        f"STALE: {race_name} (round {stale_round}) was {days_ago} days ago "
        f"and has not been posted (last_posted_round="
        f"{last_posted_round})."
    )
    logger.warning(msg)
    return DetectionResult(action=ACTION_STALE, round=stale_round, message=msg)


def load_state(path: str | Path, season: int) -> dict:
    """Load pipeline state from JSON, or return defaults if the file is missing.

    If the stored ``season`` differs from the requested *season*, reset to a
    fresh state so a prior year's ``last_posted_round`` cannot suppress round 1.
    """
    state_path = Path(path)
    if not state_path.exists():
        return _default_state(season)

    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not read state file %s (%s); starting fresh.", path, exc)
        return _default_state(season)

    if not isinstance(raw, dict):
        logger.warning("State file %s is not a JSON object; starting fresh.", path)
        return _default_state(season)

    if raw.get("season") != season:
        return _default_state(season)

    defaults = _default_state(season)
    merged = {**defaults, **raw}
    merged["season"] = season
    return merged


def save_state(path: str | Path, state: dict) -> None:
    """Write pipeline state atomically (tmp file + replace)."""
    state_path = Path(path)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        dir=state_path.parent, prefix=".pipeline_state.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=2)
            handle.write("\n")
        os.replace(tmp_path, state_path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


@dataclass
class DetectionResult:
    """Outcome of a single ``detect_and_post`` invocation."""

    action: str
    round: int | None
    message: str
    posted: bool = False


def _build_and_post(
    con: duckdb.DuckDBPyConnection,
    season: int,
    round: int,
    webhook_url: str,
    top_n: int,
) -> bool:
    """Build and post the recap for one round (same path as ``__main__ --post``)."""
    podium = get_podium(con, season, round)
    results = build_recap(
        con, season, round, story_main.get_modules(), top_n=top_n
    )
    standings = get_standings_snapshot(con, season, round)
    story_texts = [result.text for result in results if result.text]

    if not (podium or story_texts or standings):
        logger.warning("No recap content for %d round %d; skipping post.", season, round)
        return False

    parts = parts_from_recap(podium, story_texts, standings)
    embed = build_embed(parts)
    return post_recap(webhook_url, embed)


def _clear_pending(state: dict) -> None:
    state["pending_round"] = None
    state["pending_fingerprint"] = None
    state["pending_seen_count"] = 0


def _dry_run_suffix(msg: str) -> str:
    """Append a dry-run marker unless the message already carries one."""
    if msg.endswith("(dry run).") or msg.endswith("(dry run)"):
        return msg
    if msg.endswith("."):
        return f"{msg[:-1]} (dry run)."
    return f"{msg} (dry run)."


def detect_and_post(
    con: duckdb.DuckDBPyConnection,
    season: int,
    state_path: str | Path,
    webhook_url: str | None,
    dry_run: bool = False,
    top_n: int = DEFAULT_TOP_N,
) -> DetectionResult:
    """Detect a new stable round and post its recap (or report why not).

    See module docstring for the stability state machine.  ``dry_run=True`` reads
    the current state file and reports what a real run *would* do next — no
    ``save_state`` calls, no Discord post, no mutation of ``pipeline_state.json``.
    """
    latest = get_latest_available_round(con, season)
    if latest is None:
        # No results at all — but a race may be overdue.
        state = load_state(state_path, season)
        last_posted = int(state["last_posted_round"])
        stale = check_staleness(con, season, last_posted)
        if stale is not None:
            return stale
        msg = f"No race results found for season {season}."
        if dry_run:
            msg = _dry_run_suffix(msg)
        logger.info(msg)
        return DetectionResult(action=ACTION_NO_DATA, round=None, message=msg)

    state = load_state(state_path, season)
    last_posted = int(state["last_posted_round"])

    if latest <= last_posted:
        # All available results posted — but a newer race may be overdue.
        stale = check_staleness(con, season, last_posted)
        if stale is not None:
            return stale
        msg = f"Round {latest} already posted (last_posted_round={last_posted})."
        if dry_run:
            msg = _dry_run_suffix(msg)
        logger.info(msg)
        return DetectionResult(
            action=ACTION_ALREADY_POSTED, round=latest, message=msg
        )

    candidate = latest
    current_fp = compute_round_fingerprint(con, season, candidate)
    pending_round = state.get("pending_round")

    if pending_round != candidate:
        if not dry_run:
            state["pending_round"] = candidate
            state["pending_fingerprint"] = current_fp
            state["pending_seen_count"] = 1
            save_state(state_path, state)
            msg = (
                f"Round {candidate} seen for the first time; "
                f"awaiting stability (1/{STABILITY_THRESHOLD})."
            )
        else:
            msg = (
                f"Round {candidate} would await stability "
                f"(1/{STABILITY_THRESHOLD}) (dry run)."
            )
        logger.info(msg)
        return DetectionResult(action=ACTION_PENDING, round=candidate, message=msg)

    if current_fp != state.get("pending_fingerprint"):
        if not dry_run:
            state["pending_fingerprint"] = current_fp
            state["pending_seen_count"] = 1
            save_state(state_path, state)
            msg = (
                f"Round {candidate} results changed; "
                f"restarting stability (1/{STABILITY_THRESHOLD})."
            )
        else:
            msg = (
                f"Round {candidate} would restart stability "
                f"(1/{STABILITY_THRESHOLD}) (dry run)."
            )
        logger.info(msg)
        return DetectionResult(
            action=ACTION_RESULTS_CHANGED, round=candidate, message=msg
        )

    # Same fingerprint as last check — increment stability counter.
    seen = int(state.get("pending_seen_count", 0)) + 1

    if seen < STABILITY_THRESHOLD:
        if not dry_run:
            state["pending_seen_count"] = seen
            save_state(state_path, state)
            msg = (
                f"Round {candidate} stable ({seen}/{STABILITY_THRESHOLD}); "
                "waiting one more check."
            )
        else:
            msg = (
                f"Round {candidate} would await stability "
                f"({seen}/{STABILITY_THRESHOLD}) (dry run)."
            )
        logger.info(msg)
        return DetectionResult(
            action=ACTION_AWAITING_STABILITY, round=candidate, message=msg
        )

    # STABLE — ready to post (or dry-run preview).
    if dry_run:
        msg = (
            f"Round {candidate} is stable ({seen}/{STABILITY_THRESHOLD}); "
            "would post recap (dry run)."
        )
        logger.info(msg)
        return DetectionResult(action=ACTION_WOULD_POST, round=candidate, message=msg)

    state["pending_seen_count"] = seen

    if not webhook_url:
        msg = "Webhook URL is required to post but was not provided."
        logger.error(msg)
        save_state(state_path, state)
        return DetectionResult(
            action=ACTION_POST_FAILED, round=candidate, message=msg
        )

    if _build_and_post(con, season, candidate, webhook_url, top_n):
        state["last_posted_round"] = candidate
        _clear_pending(state)
        save_state(state_path, state)
        msg = f"Posted recap for round {candidate}."
        logger.info(msg)
        return DetectionResult(
            action=ACTION_POSTED, round=candidate, message=msg, posted=True
        )

    save_state(state_path, state)
    msg = (
        f"Failed to post recap for round {candidate}; "
        "will retry on next run."
    )
    logger.error(msg)
    return DetectionResult(
        action=ACTION_POST_FAILED, round=candidate, message=msg
    )


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description=(
            "Detect a new stable race round and post its recap to Discord."
        ),
    )
    parser.add_argument(
        "--season",
        type=int,
        default=DEFAULT_SEASON,
        help=f"Season year (default: {DEFAULT_SEASON}).",
    )
    parser.add_argument(
        "--state",
        type=str,
        default=DEFAULT_STATE_PATH,
        help=f"Pipeline state JSON path (default: {DEFAULT_STATE_PATH}).",
    )
    parser.add_argument(
        "--db",
        type=str,
        default=DEFAULT_DB_PATH,
        help=f"Path to the DuckDB file (default: {DEFAULT_DB_PATH}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview the next action from current state without writing or posting.",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=DEFAULT_TOP_N,
        help=f"Number of story lines in the recap (default: {DEFAULT_TOP_N}).",
    )
    return parser.parse_args()


def main() -> None:
    """CLI entry point for the auto-detector."""
    args = parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    webhook_url: str | None = None
    if not args.dry_run:
        webhook_url = load_webhook_url()
        if not webhook_url:
            print(
                "error: DISCORD_WEBHOOK_URL is not set. Set it in the environment "
                "or a .env file at the project root before posting.",
                file=sys.stderr,
            )
            sys.exit(1)

    con = get_connection(args.db)
    try:
        result = detect_and_post(
            con,
            args.season,
            args.state,
            webhook_url,
            dry_run=args.dry_run,
            top_n=args.top,
        )
    finally:
        con.close()

    print(result.message)
    if result.action in (ACTION_POST_FAILED, ACTION_STALE):
        sys.exit(1)


if __name__ == "__main__":
    main()
