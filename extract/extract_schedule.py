"""
Extract the F1 race schedule (calendar) from the Jolpica API and load into
DuckDB.

The schedule is the calendar of races for a season — when each round is
scheduled to take place.  It is used by the staleness detector to distinguish
"nothing should have happened yet" from "a race happened and its results never
arrived."

Usage:
    python -m extract.extract_schedule              # defaults to current year
    python -m extract.extract_schedule --season 2025

Endpoint:
    {season}/races → MRData.RaceTable.Races[]

Each Race object carries at minimum: season, round, raceName, date.
"""

import argparse
import json
import logging
import os
from pathlib import Path

import duckdb

from extract.jolpica_client import JolpicaClient

logger = logging.getLogger(__name__)

# Project root is one level up from this file's directory.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "f1.duckdb"


# ---------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------

def fetch_schedule_pages(client: JolpicaClient, season: int) -> list[dict]:
    """
    Paginate through /{season}/races and return all MRData pages.

    Args:
        client: Configured JolpicaClient instance.
        season: Championship year.
    """
    endpoint = f"{season}/races"
    pages: list[dict] = []
    for page in client.paginate(endpoint):
        pages.append(page)
    logger.info(
        "Fetched %d page(s) for race schedule, season %d",
        len(pages), season,
    )
    return pages


# ---------------------------------------------------------------------------
# Save raw JSON
# ---------------------------------------------------------------------------

def save_raw_json(pages: list[dict], season: int) -> Path:
    """Dump the raw API pages (unmodified) to data/raw/."""
    os.makedirs(RAW_DIR, exist_ok=True)
    out_path = RAW_DIR / f"f1_race_schedule_{season}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(pages, f, indent=2)
    logger.info("Wrote raw JSON to %s", out_path)
    return out_path


# ---------------------------------------------------------------------------
# Flatten
# ---------------------------------------------------------------------------

def flatten_races(pages: list[dict]) -> list[dict]:
    """
    Flatten the nested API response into one dict per (season, round).

    Extracts the minimum columns needed for the staleness check:
    season, round, race_name, race_date.
    """
    rows: list[dict] = []
    for page in pages:
        races = page.get("RaceTable", {}).get("Races", [])
        for race in races:
            rows.append(
                {
                    "season": int(race["season"]),
                    "round": int(race["round"]),
                    "race_name": race["raceName"],
                    "race_date": race["date"],  # ISO string YYYY-MM-DD
                }
            )
    logger.info("Flattened %d race schedule rows", len(rows))
    return rows


# ---------------------------------------------------------------------------
# Load into DuckDB
# ---------------------------------------------------------------------------

def load_race_schedule(
    rows: list[dict], season: int, con: duckdb.DuckDBPyConnection
) -> int:
    """
    Write rows into raw.race_schedule, replacing any existing data for
    *season* so the operation is idempotent.

    Returns the number of rows inserted.
    """
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    con.execute("""
        CREATE TABLE IF NOT EXISTS raw.race_schedule (
            season     INTEGER  NOT NULL,
            round      INTEGER  NOT NULL,
            race_name  VARCHAR  NOT NULL,
            race_date  DATE     NOT NULL,
            PRIMARY KEY (season, round)
        )
    """)

    con.execute(
        "DELETE FROM raw.race_schedule WHERE season = ?", [season]
    )
    logger.info("Cleared existing race schedule for season %d", season)

    if rows:
        con.executemany(
            """
            INSERT INTO raw.race_schedule (
                season, round, race_name, race_date
            ) VALUES (?, ?, ?, ?)
            """,
            [
                (
                    r["season"],
                    r["round"],
                    r["race_name"],
                    r["race_date"],
                )
                for r in rows
            ],
        )

    inserted = con.execute(
        "SELECT count(*) FROM raw.race_schedule WHERE season = ?",
        [season],
    ).fetchone()[0]

    logger.info("Inserted %d rows into raw.race_schedule", inserted)
    return inserted


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract F1 race schedule and load into DuckDB."
    )
    parser.add_argument(
        "--season",
        type=int,
        default=2025,
        help="Season year to extract (default: 2025)",
    )
    args = parser.parse_args()
    season: int = args.season

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    client = JolpicaClient()

    # --- Fetch schedule ---
    pages = fetch_schedule_pages(client, season)
    raw_path = save_raw_json(pages, season)
    rows = flatten_races(pages)

    # --- Load into DuckDB ---
    os.makedirs(DATA_DIR, exist_ok=True)
    con = duckdb.connect(str(DB_PATH))
    try:
        count = load_race_schedule(rows, season, con)
    finally:
        con.close()

    # Determine the round range for the summary line.
    if rows:
        rounds = sorted(r["round"] for r in rows)
        round_info = f"rounds {rounds[0]}-{rounds[-1]}"
    else:
        round_info = "no rounds"

    # Final human-readable summary (print, not logging, per convention).
    print(
        f"{count} rows written to raw.race_schedule "
        f"(season {season}, {round_info}) | "
        f"raw JSON: {raw_path}"
    )


if __name__ == "__main__":
    main()
