"""
Extract OFFICIAL championship standings (driver + constructor) from the
Jolpica F1 API and load into DuckDB.

These are the *authoritative* standings published by the FIA / Jolpica.
They are landed separately from the race-results extractor and will be
used later as a reconciliation check against our own derived standings
in ``mart_championship_progression``.

Usage:
    python -m extract.extract_standings              # defaults to 2025
    python -m extract.extract_standings --season 2024

Endpoints:
    {season}/driverStandings       → MRData.StandingsTable.StandingsLists[].DriverStandings[]
    {season}/constructorStandings  → MRData.StandingsTable.StandingsLists[].ConstructorStandings[]

Notes:
    - Nesting is one level deeper than race results: StandingsTable →
      StandingsLists[] → the standings array.  StandingsLists normally has
      one entry for a full-season query; each entry carries its own
      ``season`` and ``round``.
    - A full-season query returns end-of-season standings only (e.g.
      round 24 for 2025).  Historical per-round standings would require
      per-round queries and are deferred.
    - DriverStandings carry a ``Constructors`` *array*.  A driver who
      changed teams mid-season may have >1 entry; we take the **last**
      element (``Constructors[-1].constructorId``) as the current team.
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

def fetch_standings_pages(
    client: JolpicaClient, season: int, kind: str
) -> list[dict]:
    """
    Paginate through /{season}/{kind}Standings and return all MRData pages.

    Args:
        client: Configured JolpicaClient instance.
        season: Championship year.
        kind: ``"driver"`` or ``"constructor"``.
    """
    endpoint = f"{season}/{kind}Standings"
    pages: list[dict] = []
    for page in client.paginate(endpoint):
        pages.append(page)
    logger.info(
        "Fetched %d page(s) for %s standings, season %d",
        len(pages), kind, season,
    )
    return pages


# ---------------------------------------------------------------------------
# Save raw JSON
# ---------------------------------------------------------------------------

def save_raw_json(pages: list[dict], season: int, kind: str) -> Path:
    """Dump the raw API pages (unmodified) to data/raw/."""
    os.makedirs(RAW_DIR, exist_ok=True)
    out_path = RAW_DIR / f"f1_{kind}_standings_{season}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(pages, f, indent=2)
    logger.info("Wrote raw JSON to %s", out_path)
    return out_path


# ---------------------------------------------------------------------------
# Flatten
# ---------------------------------------------------------------------------

def flatten_driver_standings(pages: list[dict]) -> list[dict]:
    """
    Flatten the nested API response into one dict per (season, round, driver).

    ``Constructors[-1].constructorId`` is taken as the driver's current team
    (the last element reflects the most recent team if a mid-season switch
    occurred).  Each row carries the original standing object as
    ``raw_standing`` so nothing is lost in the flattening.
    """
    rows: list[dict] = []
    for page in pages:
        standings_lists = (
            page.get("StandingsTable", {}).get("StandingsLists", [])
        )
        for sl in standings_lists:
            round_num = int(sl["round"])
            season = int(sl["season"])

            for standing in sl.get("DriverStandings", []):
                # Collapse Constructors array — take the last entry.
                constructors = standing.get("Constructors", [])
                constructor_id = (
                    constructors[-1]["constructorId"] if constructors else None
                )

                rows.append(
                    {
                        "season": season,
                        "round": round_num,
                        "position": (
                            int(standing["position"])
                            if standing["position"].isdigit()
                            else None
                        ),
                        "position_text": standing["positionText"],
                        "points": float(standing["points"]),
                        "wins": int(standing["wins"]),
                        "driver_id": standing["Driver"]["driverId"],
                        "constructor_id": constructor_id,
                        "raw_standing": json.dumps(standing),
                    }
                )
    logger.info("Flattened %d driver standing rows", len(rows))
    return rows


def flatten_constructor_standings(pages: list[dict]) -> list[dict]:
    """
    Flatten the nested API response into one dict per (season, round, constructor).

    Constructor standings use a singular ``Constructor`` object (not an array).
    Each row carries the original standing object as ``raw_standing``.
    """
    rows: list[dict] = []
    for page in pages:
        standings_lists = (
            page.get("StandingsTable", {}).get("StandingsLists", [])
        )
        for sl in standings_lists:
            round_num = int(sl["round"])
            season = int(sl["season"])

            for standing in sl.get("ConstructorStandings", []):
                rows.append(
                    {
                        "season": season,
                        "round": round_num,
                        "position": (
                            int(standing["position"])
                            if standing["position"].isdigit()
                            else None
                        ),
                        "position_text": standing["positionText"],
                        "points": float(standing["points"]),
                        "wins": int(standing["wins"]),
                        "constructor_id": standing["Constructor"]["constructorId"],
                        "raw_standing": json.dumps(standing),
                    }
                )
    logger.info("Flattened %d constructor standing rows", len(rows))
    return rows


# ---------------------------------------------------------------------------
# Load into DuckDB
# ---------------------------------------------------------------------------

def load_driver_standings(rows: list[dict], season: int, con: duckdb.DuckDBPyConnection) -> int:
    """
    Write rows into raw.driver_standings, replacing any existing data for
    *season* so the operation is idempotent.

    Returns the number of rows inserted.
    """
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    con.execute("""
        CREATE TABLE IF NOT EXISTS raw.driver_standings (
            season         INTEGER  NOT NULL,
            round          INTEGER  NOT NULL,
            position       INTEGER,
            position_text  VARCHAR  NOT NULL,
            points         DOUBLE   NOT NULL,
            wins           INTEGER  NOT NULL,
            driver_id      VARCHAR  NOT NULL,
            constructor_id VARCHAR  NOT NULL,
            raw_standing   JSON     NOT NULL,
            PRIMARY KEY (season, round, driver_id)
        )
    """)

    con.execute(
        "DELETE FROM raw.driver_standings WHERE season = ?", [season]
    )
    logger.info("Cleared existing driver standings for season %d", season)

    if rows:
        con.executemany(
            """
            INSERT INTO raw.driver_standings (
                season, round, position, position_text, points,
                wins, driver_id, constructor_id, raw_standing
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r["season"],
                    r["round"],
                    r["position"],
                    r["position_text"],
                    r["points"],
                    r["wins"],
                    r["driver_id"],
                    r["constructor_id"],
                    r["raw_standing"],
                )
                for r in rows
            ],
        )

    inserted = con.execute(
        "SELECT count(*) FROM raw.driver_standings WHERE season = ?",
        [season],
    ).fetchone()[0]

    logger.info("Inserted %d rows into raw.driver_standings", inserted)
    return inserted


def load_constructor_standings(rows: list[dict], season: int, con: duckdb.DuckDBPyConnection) -> int:
    """
    Write rows into raw.constructor_standings, replacing any existing data
    for *season* so the operation is idempotent.

    Returns the number of rows inserted.
    """
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    con.execute("""
        CREATE TABLE IF NOT EXISTS raw.constructor_standings (
            season         INTEGER  NOT NULL,
            round          INTEGER  NOT NULL,
            position       INTEGER,
            position_text  VARCHAR  NOT NULL,
            points         DOUBLE   NOT NULL,
            wins           INTEGER  NOT NULL,
            constructor_id VARCHAR  NOT NULL,
            raw_standing   JSON     NOT NULL,
            PRIMARY KEY (season, round, constructor_id)
        )
    """)

    con.execute(
        "DELETE FROM raw.constructor_standings WHERE season = ?", [season]
    )
    logger.info("Cleared existing constructor standings for season %d", season)

    if rows:
        con.executemany(
            """
            INSERT INTO raw.constructor_standings (
                season, round, position, position_text, points,
                wins, constructor_id, raw_standing
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r["season"],
                    r["round"],
                    r["position"],
                    r["position_text"],
                    r["points"],
                    r["wins"],
                    r["constructor_id"],
                    r["raw_standing"],
                )
                for r in rows
            ],
        )

    inserted = con.execute(
        "SELECT count(*) FROM raw.constructor_standings WHERE season = ?",
        [season],
    ).fetchone()[0]

    logger.info("Inserted %d rows into raw.constructor_standings", inserted)
    return inserted


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract F1 championship standings and load into DuckDB."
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

    # --- Driver standings ---
    driver_pages = fetch_standings_pages(client, season, "driver")
    driver_raw_path = save_raw_json(driver_pages, season, "driver")
    driver_rows = flatten_driver_standings(driver_pages)

    # --- Constructor standings ---
    constructor_pages = fetch_standings_pages(client, season, "constructor")
    constructor_raw_path = save_raw_json(constructor_pages, season, "constructor")
    constructor_rows = flatten_constructor_standings(constructor_pages)

    # --- Load both into DuckDB (single connection) ---
    os.makedirs(DATA_DIR, exist_ok=True)
    con = duckdb.connect(str(DB_PATH))
    try:
        driver_count = load_driver_standings(driver_rows, season, con)
        constructor_count = load_constructor_standings(
            constructor_rows, season, con
        )
    finally:
        con.close()

    # Determine the round for the summary line.
    driver_round = driver_rows[0]["round"] if driver_rows else "?"
    constructor_round = constructor_rows[0]["round"] if constructor_rows else "?"

    # Final human-readable summary (print, not logging, per spec).
    print(
        f"{driver_count} rows written to raw.driver_standings "
        f"(season {season}, round {driver_round}) | "
        f"raw JSON: {driver_raw_path}"
    )
    print(
        f"{constructor_count} rows written to raw.constructor_standings "
        f"(season {season}, round {constructor_round}) | "
        f"raw JSON: {constructor_raw_path}"
    )


if __name__ == "__main__":
    main()
