"""Opt-in storage of successful HTTP responses, never Python objects."""

import json
import sqlite3
import time
from collections.abc import Callable
from datetime import datetime
from os import PathLike
from pathlib import Path
from typing import TypeVar

from .errors import CacheError, ParseError
from .jra import JST

T = TypeVar("T")
Body = TypeVar("Body")

DAY = 86400
DEFAULT_TTL: dict[str, float] = {
    "entry": 0,
    "result": 30 * DAY,
    "horse": 30 * DAY,
    "cal": DAY,
    "odds": 0,
    "votes": 30 * DAY,
}


class ResponseCache:
    def __init__(self, directory: str | PathLike[str], ttl: dict[str, float]) -> None:
        self.ttl = ttl
        path = Path(directory).expanduser()
        try:
            path.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(str(path / "keibascraper-v4.sqlite3"))
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS responses (
                    kind TEXT NOT NULL, entity TEXT NOT NULL,
                    fetched REAL NOT NULL, body TEXT NOT NULL,
                    PRIMARY KEY (kind, entity)
                )
            """)
        except (OSError, sqlite3.Error) as exc:
            if hasattr(self, "db"):
                self.db.close()
            raise CacheError(f"Cannot open cache in {path}") from exc

    def read(
        self,
        kind: str,
        entity: str,
        fetch: Callable[[], Body],
        parse: Callable[[Body], T],
        force_refresh: bool,
    ) -> T:
        ttl = self.ttl[kind]
        if not ttl:
            return parse(fetch())

        key = (kind, entity)
        if not force_refresh:
            try:
                row = self.db.execute(
                    "SELECT fetched, body FROM responses WHERE kind=? AND entity=?", key
                ).fetchone()
            except sqlite3.Error as exc:
                raise CacheError(f"Cannot read cached {kind} for {entity}") from exc
            if row and 0 <= time.time() - row[0] < ttl:
                try:
                    cached = row[1]
                    if kind in ("odds", "cal"):
                        cached = json.loads(cached)
                        if kind == "odds" and not (
                            isinstance(cached, dict) and all(isinstance(v, str) for v in cached.values())
                        ):
                            raise ParseError("Invalid cached odds pages")
                        if kind == "odds" and "_fetched_date" not in cached:
                            # Older snapshots only have the SQLite insertion timestamp.
                            cached["_fetched_date"] = datetime.fromtimestamp(row[0], JST).strftime(
                                "%Y%m%d"
                            )
                        if kind == "cal" and len(entity) == 6:
                            # Old monthly lists assumed 12 races per meeting.
                            cached = cached.get("listed_ids") if isinstance(cached, dict) else None
                        if kind == "cal" and not (
                            isinstance(cached, list) and all(isinstance(v, str) for v in cached)
                        ):
                            raise ParseError("Invalid cached calendar")
                    return parse(cached)
                except (ParseError, json.JSONDecodeError):
                    # Older saved pages may no longer match the installed rules.
                    pass

        body = fetch()
        result = parse(body)
        # Serialize a complete, validated snapshot only at the storage boundary.
        payload = {"listed_ids": body} if kind == "cal" and len(entity) == 6 else body
        stored = (
            payload if isinstance(payload, (str, bytes)) else json.dumps(payload, ensure_ascii=False)
        )
        try:
            with self.db:
                self.db.execute(
                    "INSERT OR REPLACE INTO responses (kind, entity, fetched, body) VALUES (?, ?, ?, ?)",
                    (*key, time.time(), stored),
                )
        except sqlite3.Error as exc:
            raise CacheError(f"Cannot cache {kind} for {entity}") from exc
        return result

    def clear(self, kind: str | None, entity: str | None) -> int:
        try:
            with self.db:
                deleted = self.db.execute(
                    "DELETE FROM responses WHERE (? IS NULL OR kind=?) AND (? IS NULL OR entity=?)",
                    (kind, kind, entity, entity),
                )
            return deleted.rowcount
        except sqlite3.Error as exc:
            raise CacheError("Cannot clear cached responses") from exc

    def close(self) -> None:
        self.db.close()
