"""
Extract sprint race results from the Jolpica F1 API and load into DuckDB.

Usage:
    python -m extract.extract_sprint              # defaults to 2025
    python -m extract.extract_sprint --season 2024

Steps:
    1. Fetch all pages of /{season}/sprint via JolpicaClient.paginate().
       This is the batch endpoint — it returns all sprint rounds for
       the season in one paginated set.  Rounds without a sprint are
       simply absent (Races[] empty).
    2. Write raw API pages to data/raw/f1_sprint_{season}.json.
    3. Flatten each SprintResult into one row and INSERT into
       raw.sprint_results (idempotent — existing rows for the season
       are deleted first).

The sprint envelope is race-shaped:
    MRData.RaceTable.Races[].SprintResults[]
Each SprintResult carries: position, positionText, points, grid, laps,
status, Driver{driverId}, Constructor{constructorId}.

Not every round has a sprint (2025 has 6 of 24).  The batch endpoint
returns only sprint rounds, so no special empty-round handling is needed.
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


def fetch_pages(client: JolpicaClient, season: int) -> list[dict]:
    """Paginate through /{season}/sprint and return all MRData pages."""
    pages: list[dict] = []
    for page in client.paginate(f"{season}/sprint"):
        pages.append(page)
    logger.info(
        "Fetched %d page(s) from API for sprint season %d", len(pages), season
    )
    return pages


def save_raw_json(pages: list[dict], season: int) -> Path:
    """Dump the raw API pages (unmodified) to data/raw/."""
    os.makedirs(RAW_DIR, exist_ok=True)
    out_path = RAW_DIR / f"f1_sprint_{season}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(pages, f, indent=2)
    logger.info("Wrote raw JSON to %s", out_path)
    return out_path


def flatten_sprint_results(pages: list[dict], season: int) -> list[dict]:
    """
    Flatten the nested API response into one dict per (season, round, driver).

    Each row carries the original SprintResult object as ``raw_result`` so
    nothing is lost in the flattening.
    """
    rows: list[dict] = []
    for page in pages:
        races = page.get("RaceTable", {}).get("Races", [])
        for race in races:
            round_num = race["round"]
            race_name = race["raceName"]
            circuit_id = race["Circuit"]["circuitId"]
            race_date = race["date"]  # "YYYY-MM-DD" string

            for result in race.get("SprintResults", []):
                rows.append(
                    {
                        "season": int(season),
                        "round": int(round_num),
                        "race_name": race_name,
                        "circuit_id": circuit_id,
                        "race_date": race_date,
                        "driver_id": result["Driver"]["driverId"],
                        "constructor_id": result["Constructor"]["constructorId"],
                        "grid": int(result["grid"]),
                        "position": (
                            int(result["position"])
                            if result["position"].isdigit()
                            else None
                        ),
                        "points": float(result["points"]),
                        "status_text": result["status"],
                        "raw_result": json.dumps(result),
                    }
                )
    logger.info(
        "Flattened %d sprint result rows for season %d", len(rows), season
    )
    return rows


def load_to_duckdb(rows: list[dict], season: int) -> int:
    """
    Write rows into raw.sprint_results, replacing any existing data for
    *season* so the operation is idempotent.

    Returns the number of rows inserted.
    """
    os.makedirs(DATA_DIR, exist_ok=True)
    con = duckdb.connect(str(DB_PATH))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS raw")
        con.execute("""
            CREATE TABLE IF NOT EXISTS raw.sprint_results (
                season         INTEGER  NOT NULL,
                round          INTEGER  NOT NULL,
                race_name      VARCHAR  NOT NULL,
                circuit_id     VARCHAR  NOT NULL,
                race_date      DATE     NOT NULL,
                driver_id      VARCHAR  NOT NULL,
                constructor_id VARCHAR  NOT NULL,
                grid           INTEGER  NOT NULL,
                position       INTEGER,
                points         DOUBLE   NOT NULL,
                status_text    VARCHAR  NOT NULL,
                raw_result     JSON     NOT NULL,
                PRIMARY KEY (season, round, driver_id)
            )
        """)

        # Idempotent: remove existing rows for this season, then insert fresh.
        con.execute(
            "DELETE FROM raw.sprint_results WHERE season = ?", [season]
        )
        logger.info("Cleared existing sprint rows for season %d", season)

        if rows:
            con.executemany(
                """
                INSERT INTO raw.sprint_results (
                    season, round, race_name, circuit_id, race_date,
                    driver_id, constructor_id, grid, position, points,
                    status_text, raw_result
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r["season"],
                        r["round"],
                        r["race_name"],
                        r["circuit_id"],
                        r["race_date"],
                        r["driver_id"],
                        r["constructor_id"],
                        r["grid"],
                        r["position"],
                        r["points"],
                        r["status_text"],
                        r["raw_result"],
                    )
                    for r in rows
                ],
            )

        inserted = con.execute(
            "SELECT count(*) FROM raw.sprint_results WHERE season = ?",
            [season],
        ).fetchone()[0]

        logger.info("Inserted %d rows into raw.sprint_results", inserted)
        return inserted
    finally:
        con.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract F1 sprint results and load into DuckDB."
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

    # 1. Fetch from API
    pages = fetch_pages(client, season)

    # 2. Dump raw JSON
    raw_path = save_raw_json(pages, season)

    # 3. Flatten and load into DuckDB
    rows = flatten_sprint_results(pages, season)
    row_count = load_to_duckdb(rows, season)

    # Final human-readable summary (print, not logging, per spec).
    sprint_rounds = sorted({r["round"] for r in rows}) if rows else []
    print(
        f"{row_count} rows written to raw.sprint_results "
        f"(season {season}, {len(sprint_rounds)} sprint rounds: "
        f"{sprint_rounds}) | raw JSON: {raw_path}"
    )


if __name__ == "__main__":
    main()
