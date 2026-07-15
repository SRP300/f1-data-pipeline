import os
from pathlib import Path

import duckdb

def main():
    root_dir = Path(__file__).resolve().parent.parent
    db_path = root_dir / "data" / "f1.duckdb"
    fixtures_dir = root_dir / "tests" / "fixtures"

    if not fixtures_dir.exists():
        print(f"Error: Fixtures directory not found at {fixtures_dir}")
        return

    os.makedirs(db_path.parent, exist_ok=True)
    con = duckdb.connect(str(db_path))

    con.execute("CREATE SCHEMA IF NOT EXISTS raw")

    loaded_count = 0
    for csv_file in fixtures_dir.glob("*.csv"):
        table_name = csv_file.stem
        # DuckDB requires forward slashes for paths in Windows
        csv_path_str = str(csv_file).replace("\\", "/")
        print(f"Loading {table_name} from {csv_file.name}...")
        
        query = f"CREATE OR REPLACE TABLE raw.{table_name} AS SELECT * FROM read_csv_auto('{csv_path_str}')"
        con.execute(query)
        loaded_count += 1

    count = con.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'raw'").fetchone()[0]
    print(f"Loaded {loaded_count} tables from CSVs. Total tables in raw schema: {count}.")
    con.close()

if __name__ == "__main__":
    main()
