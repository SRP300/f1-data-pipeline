"""Load test fixture CSVs into data/f1.duckdb for CI / local dbt runs.

Supports multi-season fixtures.  Season directories live under
tests/fixtures/<year>/.  The table list is derived from the CSV
filenames in the first season directory found (alphabetically).
For each table the first season's CSV is loaded via CREATE OR REPLACE,
and every subsequent season is INSERTed so all seasons coexist in
one raw.<table>.
"""

import logging
import os
from pathlib import Path

import duckdb

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)


def main() -> None:
    root_dir = Path(__file__).resolve().parent.parent
    db_path = root_dir / "data" / "f1.duckdb"
    fixtures_dir = root_dir / "tests" / "fixtures"

    if not fixtures_dir.exists():
        logger.error("Fixtures directory not found at %s", fixtures_dir)
        return

    # Discover season subdirectories (sorted so behaviour is deterministic).
    season_dirs = sorted(
        [d for d in fixtures_dir.iterdir() if d.is_dir()],
        key=lambda p: p.name,
    )
    if not season_dirs:
        logger.error("No season subdirectories found in %s", fixtures_dir)
        return

    # Derive the table list from the first season directory's CSV filenames.
    table_names = sorted(f.stem for f in season_dirs[0].glob("*.csv"))
    if not table_names:
        logger.error("No CSV files found in %s", season_dirs[0])
        return

    logger.info(
        "Discovered %d tables from %s: %s",
        len(table_names),
        season_dirs[0].name,
        ", ".join(table_names),
    )
    logger.info(
        "Season directories: %s",
        ", ".join(d.name for d in season_dirs),
    )

    os.makedirs(db_path.parent, exist_ok=True)
    con = duckdb.connect(str(db_path))
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")

    for table_name in table_names:
        first = True
        for season_dir in season_dirs:
            csv_file = season_dir / f"{table_name}.csv"
            if not csv_file.exists():
                logger.warning(
                    "Missing %s.csv in %s — skipping this season for table",
                    table_name,
                    season_dir.name,
                )
                continue

            csv_path_str = str(csv_file).replace("\\", "/")

            if first:
                # CREATE from the first season's CSV (schema inferred).
                con.execute(
                    f"CREATE OR REPLACE TABLE raw.{table_name} "
                    f"AS SELECT * FROM read_csv_auto('{csv_path_str}')"
                )
                first = False
                logger.info(
                    "  %s: created from %s/%s.csv",
                    table_name,
                    season_dir.name,
                    table_name,
                )
            else:
                # INSERT subsequent seasons into the same table.
                con.execute(
                    f"INSERT INTO raw.{table_name} "
                    f"SELECT * FROM read_csv_auto('{csv_path_str}')"
                )
                logger.info(
                    "  %s: appended %s/%s.csv",
                    table_name,
                    season_dir.name,
                    table_name,
                )

    # Report per-season row counts for each table.
    logger.info("")
    logger.info("Row counts per season:")
    for table_name in table_names:
        rows = con.execute(
            f"SELECT season, count(*) AS cnt "
            f"FROM raw.{table_name} "
            f"GROUP BY season ORDER BY season"
        ).fetchall()
        for season, cnt in rows:
            logger.info("  raw.%-25s season=%s  rows=%d", table_name, season, cnt)

    total_tables = con.execute(
        "SELECT count(*) FROM information_schema.tables "
        "WHERE table_schema = 'raw'"
    ).fetchone()[0]
    logger.info("")
    logger.info("Done. %d tables in raw schema.", total_tables)
    con.close()


if __name__ == "__main__":
    main()

