"""Transport and public API. One Client per calling thread."""

import math
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date
from email.utils import parsedate_to_datetime
from os import PathLike
from threading import Lock
from typing import Literal, TypeVar, overload

import requests

from . import jra, votes
from .cache import DEFAULT_TTL, ResponseCache
from .errors import DataNotFoundError, FetchError, ParseError
from .horse import parse_horse
from .jra import Number, cname, number, race_key
from .odds import parse_odds, tokens
from .race import parse_race
from .records import HorseData, OddsData, RaceData, VotesData

_RETRY_STATUS = {408, 429, 500, 502, 503, 504}
_T = TypeVar("_T")
_Body = TypeVar("_Body")
_Client = TypeVar("_Client", bound="Client")
Kind = Literal["entry", "result", "horse", "odds", "votes"]
LoadData = RaceData | HorseData | OddsData | VotesData


def _seconds(value: float, name: str) -> float:
    if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite, non-negative number of seconds")
    return value


def _retry_after(response: requests.Response | None) -> float:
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

    def __init__(
        self,
        *,
        cache_dir: str | PathLike[str] | None = None,
        cache_ttl: dict[str, float] | None = None,
        interval: float = 2.5,
        retries: int = 2,
        timeout: float = 20,
    ) -> None:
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

        self._report: dict[str, VotesData] = {}
        self._report_ttl = ttl["votes"]
        self._report_until = 0.0
        self._resources = ExitStack()
        self._cache = ResponseCache(cache_dir, ttl) if cache_dir is not None else None
        if self._cache is not None:
            self._resources.callback(self._cache.close)
        self._sessions: dict[str, requests.Session] = {}
        self._lock = Lock()
        self._next_request = 0.0
        self._closed = False

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("Client is closed")

    def __enter__(self: _Client) -> _Client:  # noqa: PYI019 (Python 3.10)
        self._ensure_open()
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        """Release all connections. Safe to call repeatedly."""
        self._report.clear()
        self._closed = True
        self._resources.close()

    def clear_cache(self, data_type: str | None = None, entity_id: str | None = None) -> int:
        """Delete all, one type, or one entity's pages. Return the number deleted."""
        self._ensure_open()
        if data_type is not None and data_type not in DEFAULT_TTL:
            raise ValueError(f"Unknown cache type: {data_type}")
        if data_type is None and entity_id is not None:
            raise ValueError("entity_id requires a data_type")
        if data_type is None or data_type == "votes":
            if entity_id is not None:
                race_key(entity_id)
                entity_id = entity_id[:-2]
            if entity_id is None or any(rid.startswith(entity_id) for rid in self._report):
                self._report.clear()
        return self._cache.clear(data_type, entity_id) if self._cache else 0

    def _reserve(self) -> None:
        # One start slot for the initial seven requests, one for each retry.
        while True:
            with self._lock:
                now = time.monotonic()
                delay = self._next_request - now
                if delay <= 0:
                    self._next_request = now + self.interval
                    return
            # Another worker may extend the shared deadline while we sleep.
            time.sleep(delay)

    def _session(self, lane: str) -> requests.Session:
        if lane not in self._sessions:
            self._sessions[lane] = self._resources.enter_context(requests.Session())
        return self._sessions[lane]

    def _request(self, screen: str, token: str, lane: str = "") -> str:
        url = f"https://jra.jp/JRADB/access{screen.upper()}.html"
        return self._send(url, token, lane).decode("cp932", errors="replace")

    def _send(self, url: str, token: str | None = None, lane: str = "") -> bytes:
        session = self._session(lane)
        attempt = 0
        while True:
            if not lane or attempt:
                self._reserve()
            try:
                if token is None:
                    response = session.get(url, timeout=self.timeout)
                else:
                    response = session.post(url, data={"cname": token}, timeout=self.timeout)
                response.raise_for_status()
                return response.content
            except requests.RequestException as exc:
                transient = (exc.response is not None and exc.response.status_code in _RETRY_STATUS) or (
                    isinstance(exc, (requests.Timeout, requests.ConnectionError))
                    and not isinstance(exc, requests.exceptions.SSLError)
                )
                if transient:
                    wait = max(2 ** min(attempt, 5), _retry_after(exc.response))
                    with self._lock:
                        self._next_request = max(self._next_request, time.monotonic() + wait)
                if not transient or attempt >= self.retries:
                    raise FetchError(
                        f"Failed to load {url} ({token}) after {attempt + 1} attempts"
                    ) from exc
                attempt += 1

    def _votes(self, rid: str, refresh: bool) -> VotesData:
        def fetch() -> bytes:
            try:
                index = self._send(f"{votes.BASE}{rid[:4]}.html").decode("cp932", errors="replace")
                return self._send(votes.report_url(index, rid))
            except FetchError as exc:
                cause = exc.__cause__
                if (
                    isinstance(cause, requests.HTTPError)
                    and cause.response is not None
                    and cause.response.status_code == 404
                ):
                    raise DataNotFoundError("votes", rid, "Ticket report unavailable") from exc
                raise

        prefix = rid[:-2]
        report = self._report
        if (
            refresh
            or time.monotonic() >= self._report_until
            or not any(k.startswith(prefix) for k in report)
        ):
            report = self._read(
                "votes", prefix, fetch, lambda body: votes.parse_report(body, prefix), refresh
            )
            if self._report_ttl:
                self._report = report
                self._report_until = time.monotonic() + self._report_ttl
        if rid not in report:
            raise DataNotFoundError("votes", rid, "Race absent from ticket report")
        return votes.snapshot(report[rid])

    def _odds(self, key: str) -> dict[str, str]:
        batch = tokens(key)
        # Each worker owns a separate session. Allocate on the calling thread.
        for lane in batch:
            self._session(lane)
        self._reserve()
        # Persist the JST date with the batch so a cache hit after midnight keeps its date.
        fetched_date = jra.today().strftime("%Y%m%d")
        with ThreadPoolExecutor(max_workers=len(batch)) as pool:
            futures = {
                lane: pool.submit(self._request, "o", token, lane) for lane, token in batch.items()
            }
            pages = {k: f.result() for k, f in futures.items()}
        pages["_fetched_date"] = fetched_date
        return pages

    def _detail(self, kind: str, rid: str, key: str) -> str:
        screen = "d" if kind == "entry" else "s"
        token = cname(f"pw01{screen}de10{key}")
        html = self._request(screen, token)
        if "ＤＢ検索エラー" not in html:
            return html
        # Check the official selection page before treating a failed direct
        # link as absent. Some meetings use a different detail link.
        day = date(int(rid[:4]), int(rid[4:6]), int(rid[6:8]))
        if screen == "d":
            listing = cname("pw01dli00")
        else:
            mode = "00" if day.strftime("%Y%m") == jra.today().strftime("%Y%m") else "10"
            listing = cname("pw01skl" + mode + rid[:6])
        doc = jra.page(self._request(screen, listing), kind, rid)
        meeting = jra.meetings(doc, screen, day).get(rid[:-2])
        if meeting:
            doc = jra.page(self._request(screen, meeting), kind, rid)
            link = jra.race_links(doc, rid[:-2], screen).get(rid)
            if link:
                return self._request(screen, link) if link != token else html
        raise DataNotFoundError(kind, rid, "Not listed by JRA")

    def _read(
        self,
        kind: str,
        entity: str,
        fetch: Callable[[], _Body],
        parse: Callable[[_Body], _T],
        refresh: bool,
    ) -> _T:
        def checked(body: _Body) -> _T:
            try:
                return parse(body)
            except (ParseError, KeyError, ValueError, IndexError, TypeError) as exc:
                raise ParseError(f"Invalid {kind} data for {entity}: {exc}") from exc

        if self._cache and kind != "entry":
            return self._cache.read(kind, entity, fetch, checked, refresh)
        return checked(fetch())

    @overload
    def load(
        self, data_type: Literal["entry", "result"], entity_id: str, *, force_refresh: bool = False
    ) -> RaceData: ...
    @overload
    def load(
        self, data_type: Literal["horse"], entity_id: str, *, force_refresh: bool = False
    ) -> HorseData: ...
    @overload
    def load(
        self, data_type: Literal["odds"], entity_id: str, *, force_refresh: bool = False
    ) -> OddsData: ...
    @overload
    def load(
        self, data_type: Literal["votes"], entity_id: str, *, force_refresh: bool = False
    ) -> VotesData: ...

    def load(self, data_type: Kind, entity_id: str, *, force_refresh: bool = False) -> LoadData:
        """Fetch one JRA race, a complete odds or ticket report, or a horse with its starts."""
        self._ensure_open()
        if data_type == "horse":
            if not isinstance(entity_id, str) or not re.fullmatch("[0-9]{10}", entity_id):
                raise ValueError("Expected a 10-digit horse ID")
            return self._read(
                data_type,
                entity_id,
                lambda: self._request("u", cname("pw01dud00" + entity_id)),
                lambda body: parse_horse(body, entity_id),
                force_refresh,
            )
        key = race_key(entity_id)
        if data_type == "votes":
            return self._votes(entity_id, force_refresh)
        if data_type == "odds":
            return self._read(
                data_type,
                entity_id,
                lambda: self._odds(key),
                lambda pages: parse_odds(pages, entity_id),
                force_refresh,
            )
        if data_type not in ("entry", "result"):
            raise ValueError(f"Unknown data type: {data_type}")
        return self._read(
            data_type,
            entity_id,
            lambda: self._detail(data_type, entity_id, key),
            lambda body: parse_race(body, data_type, entity_id),
            force_refresh,
        )

    def race_list(
        self, year: Number, month: Number, day: Number | None = None, *, force_refresh: bool = False
    ) -> list[str]:
        """Return the races listed by JRA for a month or one day (JST)."""
        self._ensure_open()
        target = date(number(year), number(month), 1 if day is None else number(day))
        monthly = day is None
        key = target.strftime("%Y%m" if monthly else "%Y%m%d")

        def collect() -> list[str]:
            return jra.calendar(target, monthly, self._request)

        # Only cache completed periods, so unpublished races cannot get stuck.
        if self._cache and key < jra.today().strftime("%Y%m" if monthly else "%Y%m%d"):
            return self._read("cal", key, collect, lambda ids: ids, force_refresh)
        return collect()


@overload
def load(data_type: Literal["entry", "result"], entity_id: str) -> RaceData: ...
@overload
def load(data_type: Literal["horse"], entity_id: str) -> HorseData: ...
@overload
def load(data_type: Literal["odds"], entity_id: str) -> OddsData: ...
@overload
def load(data_type: Literal["votes"], entity_id: str) -> VotesData: ...


def load(data_type: Kind, entity_id: str) -> LoadData:
    """Load JRA data without persistent state."""
    with Client() as client:
        return client.load(data_type, entity_id)


def race_list(year: Number, month: Number, day: Number | None = None) -> list[str]:
    """Return the races listed by JRA for a month or one day (JST)."""
    with Client() as client:
        return client.race_list(year, month, day)
