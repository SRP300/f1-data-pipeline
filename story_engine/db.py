"""
Warehouse connection helper for the story engine.

The story engine only ever *reads* from the DuckDB warehouse, so it opens
connections in read-only mode.  This keeps it safe to run alongside — and
unable to accidentally mutate — the extract/dbt write path.
"""

from pathlib import Path

import duckdb

DEFAULT_DB_PATH = "data/f1.duckdb"


def get_connection(db_path: str = DEFAULT_DB_PATH) -> duckdb.DuckDBPyConnection:
    """Open a READ-ONLY DuckDB connection to the warehouse.

    Args:
        db_path: Path to the DuckDB file (default: ``data/f1.duckdb``).

    Returns:
        An open, read-only :class:`duckdb.DuckDBPyConnection`.  The caller owns
        the connection and is responsible for closing it.

    Raises:
        FileNotFoundError: If *db_path* does not exist.  (Opening a missing file
            read-only otherwise fails with a less obvious error.)
    """
    if not Path(db_path).exists():
        raise FileNotFoundError(
            f"DuckDB file not found at {db_path!r}. "
            "Run the extract + dbt build first (data/ is gitignored)."
        )
    return duckdb.connect(db_path, read_only=True)
