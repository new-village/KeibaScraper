"""Verify the documented column names, order and SQL types against the package."""

import re
import sqlite3
from pathlib import Path

from keibascraper import create_table_sql


def main():
    schema = (Path(__file__).resolve().parents[1] / "Schema.md").read_text(encoding="utf-8")
    sections = re.split(r"^### `(\w+)` Table$", schema, flags=re.MULTILINE)
    tables = dict(zip(sections[1::2], sections[2::2]))
    expected = {"race", "entry", "result", "horse", "history", "odds"}
    if tables.keys() != expected:
        raise ValueError(f"Unexpected or missing tables: {tables.keys() ^ expected}")
    db = sqlite3.connect(":memory:")
    try:
        for name, section in tables.items():
            documented = re.findall(r"^\|\s*(\w+)\s*\|\s*(TEXT|INTEGER|REAL)\s*\|",
                                    section, re.MULTILINE)
            db.execute(create_table_sql(name))
            actual = [(r[1], r[2]) for r in db.execute(f"PRAGMA table_info({name})")]
            if documented != actual:
                raise ValueError(f"Update Schema.md for {name}. Expected {actual}, got {documented}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
