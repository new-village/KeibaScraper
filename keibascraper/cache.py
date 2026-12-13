"""Opt-in storage of successful HTTP response text, never Python objects."""

import sqlite3
import time
from pathlib import Path

from .errors import CacheError, ParseError

DAY = 86400
DEFAULT_TTL = {
    "entry": 600,
    "result": 30 * DAY,
    "horse": 30 * DAY,
    "history": DAY,
    "cal": DAY,
    "odds": 0,
}


class ResponseCache:
    def __init__(self, directory, ttl):
        self.ttl = ttl
        path = Path(directory).expanduser()
        try:
            path.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(str(path / "keibascraper.sqlite3"))
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS responses (
                    kind TEXT NOT NULL, entity TEXT NOT NULL, url TEXT NOT NULL,
                    fetched REAL NOT NULL, body TEXT NOT NULL,
                    PRIMARY KEY (kind, entity, url)
                )
            """)
        except (OSError, sqlite3.Error) as exc:
            if hasattr(self, "db"):
                self.db.close()
            raise CacheError(f"Cannot open cache in {path}") from exc

    def read(self, kind, entity, url, fetch, parse, force_refresh):
        ttl = self.ttl[kind]
        if not ttl:
            return parse(fetch(url))

        key = (kind, entity, url)
        if not force_refresh:
            try:
                row = self.db.execute(
                    "SELECT fetched, body FROM responses WHERE kind=? AND entity=? AND url=?", key
                ).fetchone()
            except sqlite3.Error as exc:
                raise CacheError(f"Cannot read cached {kind} for {entity}") from exc
            if row and 0 <= time.time() - row[0] < ttl:
                try:
                    return parse(row[1])
                except ParseError:
                    # Older saved pages may no longer match the installed rules.
                    pass

        body = fetch(url)
        result = parse(body)
        try:
            with self.db:
                self.db.execute(
                    "INSERT OR REPLACE INTO responses (kind, entity, url, fetched, body) "
                    "VALUES (?, ?, ?, ?, ?)", (*key, time.time(), body)
                )
        except sqlite3.Error as exc:
            raise CacheError(f"Cannot cache {kind} for {entity}") from exc
        return result

    def clear(self, kind, entity):
        # A public horse lookup spans the pedigree and race history pages.
        try:
            with self.db:
                deleted = self.db.execute(
                    "DELETE FROM responses WHERE (? IS NULL OR kind=? OR (?='horse' AND kind='history')) "
                    "AND (? IS NULL OR entity=?)", (kind, kind, kind, entity, entity)
                )
            return deleted.rowcount
        except sqlite3.Error as exc:
            raise CacheError("Cannot clear cached responses") from exc

    def close(self):
        self.db.close()
