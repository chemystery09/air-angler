#!/usr/bin/env python3
"""Initialize (or reset) library/index/catalog.db from schema.sql.

catalog.db is a rebuildable cache, not the source of truth (see schema.sql
header). This script only creates an empty schema. Populating it from the
existing meta.yaml sidecars, projects.yaml, and audit/*.jsonl files is a
separate rebuild step — rebuild_index.py, not part of this scaffold yet.

Usage:
    python3 scripts/init_db.py [--force]

--force will delete an existing catalog.db before recreating it. Without
--force, the script refuses to overwrite an existing database.
"""
import argparse
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "schema.sql"
DB_PATH = ROOT / "library" / "index" / "catalog.db"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--force", action="store_true", help="overwrite an existing catalog.db"
    )
    args = parser.parse_args()

    if DB_PATH.exists() and not args.force:
        print(f"{DB_PATH} already exists. Re-run with --force to reset it.")
        return 1

    if DB_PATH.exists():
        DB_PATH.unlink()

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    schema_sql = SCHEMA_PATH.read_text()

    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executescript(schema_sql)
        conn.commit()
    finally:
        conn.close()

    print(f"Initialized {DB_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
