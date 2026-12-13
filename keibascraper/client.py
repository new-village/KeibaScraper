"""Synchronous client for sequential lookups across multiple races."""

import math
import time
from contextlib import ExitStack
from email.utils import parsedate_to_datetime
from os import PathLike
from typing import Any, Dict, List, Literal, Optional, Tuple, Type, Union, overload

import requests

from .cache import DEFAULT_TTL, ResponseCache
from .errors import FetchError
from .records import EntryData, HorseData, LoadData, OddsData, ResultData
from .load import (DEFAULT_HEADERS, HTTP_ERRORS, CalendarLoader, _create_session,
                   _loader_for, _response_text, browser_requests)

_TRANSIENT: Tuple[Type[Exception], ...] = (requests.Timeout, requests.ConnectionError)
_TLS_ERRORS: Tuple[Type[Exception], ...] = (requests.exceptions.SSLError,)
if browser_requests is not None:
    _TRANSIENT += (browser_requests.exceptions.Timeout, browser_requests.exceptions.ConnectionError)
    _TLS_ERRORS += (browser_requests.exceptions.SSLError,)

_RETRY_STATUS = {408, 429, 500, 502, 503, 504}


def _seconds(value, name):
    if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite, non-negative number of seconds")
    return value


def _retry_after(response):
    if response is None:
        return 0
    value = response.headers.get("Retry-After")
    if not isinstance(value, str):
        return 0
    try:
        if value.strip().isdigit():
            return int(value)
        return max(0, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


class Client:
    """Reuse sessions across calls. Use one client per thread and close it after use.

    interval sets the minimum spacing between request starts in seconds.
    retries counts extra attempts after a transient failure. Supply cache_dir
    to store successful responses and cache_ttl to override individual lifetimes.
    """

    def __init__(self, *, cache_dir: Optional[Union[str, PathLike]] = None,
                 cache_ttl: Optional[Dict[str, float]] = None, interval: float = 2.5,
                 retries: int = 2, timeout: float = 20) -> None:
        self.interval = _seconds(interval, "interval")
        self.timeout = _seconds(timeout, "timeout")
        if self.timeout == 0:
            raise ValueError("timeout must be positive")
        if type(retries) is not int or retries < 0:
            raise ValueError("retries must be a non-negative integer")
        self.retries = retries
        ttl = DEFAULT_TTL.copy()
        if cache_ttl is not None:
            if not isinstance(cache_ttl, dict):
                raise ValueError("cache_ttl must map data types to seconds")
            for kind, seconds in cache_ttl.items():
                if kind not in ttl:
                    raise ValueError(f"Unknown cache type: {kind}")
                ttl[kind] = _seconds(seconds, kind)

        self._resources = ExitStack()
        self._cache = ResponseCache(cache_dir, ttl) if cache_dir is not None else None
        if self._cache is not None:
            self._resources.callback(self._cache.close)
        self._sessions: Dict[bool, Any] = {}
        self._next_request = 0.0
        self._closed = False

    def _ensure_open(self):
        if self._closed:
            raise RuntimeError("Client is closed")

    def __enter__(self) -> "Client":
        self._ensure_open()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def close(self) -> None:
        """Release all connections. Safe to call repeatedly."""
        self._closed = True
        self._resources.close()

    @overload
    def load(self, data_type: Literal["entry"], entity_id: str, *, force_refresh: bool = False) -> EntryData: ...

    @overload
    def load(self, data_type: Literal["result"], entity_id: str, *, force_refresh: bool = False) -> ResultData: ...

    @overload
    def load(self, data_type: Literal["horse"], entity_id: str, *, force_refresh: bool = False) -> HorseData: ...

    @overload
    def load(self, data_type: Literal["odds"], entity_id: str, *, force_refresh: bool = False) -> OddsData: ...

    @overload
    def load(self, data_type: str, entity_id: str, *, force_refresh: bool = False) -> LoadData: ...

    def load(self, data_type: str, entity_id: str, *, force_refresh: bool = False) -> LoadData:
        """Like keibascraper.load, with shared sessions and optional caching."""
        self._ensure_open()
        return _loader_for(data_type)(entity_id, self, force_refresh).load()

    def race_list(self, year: Union[int, str], month: Union[int, str],
                  *, force_refresh: bool = False) -> List[str]:
        """Return race IDs for a month, using the same cache and request policy."""
        self._ensure_open()
        return CalendarLoader(year, month, self, force_refresh).load()

    def clear_cache(self, data_type: Optional[str] = None, entity_id: Optional[str] = None) -> int:
        """Delete all, one type, or one entity's pages. Return the number deleted."""
        self._ensure_open()
        if data_type is not None and data_type not in DEFAULT_TTL:
            raise ValueError(f"Unknown cache type: {data_type}")
        if data_type is None and entity_id is not None:
            raise ValueError("entity_id requires a data_type")
        return self._cache.clear(data_type, entity_id) if self._cache else 0

    def _session(self, calendar):
        # Keep Yahoo on requests, separate from the netkeiba browser session.
        if calendar not in self._sessions:
            if calendar:
                session = requests.Session()
                session.headers.update(DEFAULT_HEADERS)
            else:
                session = _create_session()
            self._resources.callback(session.close)
            self._sessions[calendar] = session
        return self._sessions[calendar]

    def _request(self, url, headers, *, calendar=False):
        session = self._session(calendar)
        for attempt in range(self.retries + 1):
            delay = self._next_request - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._next_request = time.monotonic() + self.interval
            response = None
            try:
                response = session.get(url, headers=headers, timeout=self.timeout)
                response.raise_for_status()
                return _response_text(response)
            except HTTP_ERRORS as exc:
                if response is None:
                    response = getattr(exc, "response", None)
                status = getattr(response, "status_code", None)
                transient = status in _RETRY_STATUS or (
                    status in (None, 0) and isinstance(exc, _TRANSIENT) and not isinstance(exc, _TLS_ERRORS)
                )
                if not transient:
                    raise FetchError(f"Failed to load contents from {url}") from exc
                wait = max(2 ** min(attempt, 5), _retry_after(response))
                self._next_request = max(self._next_request, time.monotonic() + wait)
                if attempt == self.retries:
                    raise FetchError(f"Failed to load contents from {url} after {attempt + 1} attempts") from exc
