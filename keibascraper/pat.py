"""Single-use, synchronous 即PAT sessions. Only purchase() can commit an order."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, suppress
from datetime import datetime, timezone
from threading import get_ident
from typing import TypeVar, overload

from . import jra
from ._pat_browser import PatPage
from ._pat_order import PatOrder
from .client import Client
from .errors import PatError
from .records import PatBet, PatDeposit, PatPurchase, PatReceipt


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _timeout(deadline: datetime | None) -> int | None:
    if deadline is None:
        return None
    if not isinstance(deadline, datetime) or deadline.utcoffset() is None:
        raise ValueError("Expected an aware confirmation deadline")
    remaining = int((deadline - _now()).total_seconds() * 1000)
    if remaining <= 0:  # Zero disables Playwright's timeout.
        raise PatError("Confirmation deadline passed")
    return min(remaining, 10_000)


def _notebook_worker() -> ThreadPoolExecutor | None:
    # Sync Playwright cannot run on a thread that already runs asyncio.
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return None
    return ThreadPoolExecutor(max_workers=1)


def _check_entry(rid: str) -> None:
    # PAT labels identify only a venue, weekday and race. JRA's public entry
    # header independently checks the full date, meeting, day and race number.
    day = datetime.strptime(rid[:8], "%Y%m%d").date()
    if (day - jra.today()).days not in (0, 1):
        raise PatError("Expected today's or tomorrow's JRA race (JST)")
    with Client(retries=0) as public:
        public.load("entry", rid)


_T = TypeVar("_T")
_PatClient = TypeVar("_PatClient", bound="PatClient")


class PatClient:
    """Use once in a with block. A purchase is a real, irreversible submission."""

    def __init__(self, *, subscriber_id: str, pin: str, pars_number: str, inet_id: str) -> None:
        values = (subscriber_id, pin, pars_number, inet_id)
        patterns = (r"(?!55)[56][0-9]{7}", r"[0-9]{4}", r"[0-9]{4}", r"[a-hj-np-zA-HJ-NP-Z0-9]{8}")
        if not all(type(v) is str and re.fullmatch(p, v) for v, p in zip(values, patterns)):
            del subscriber_id, pin, pars_number, inet_id, values
            raise ValueError("Invalid PAT credential format")
        self._credentials: tuple[str, str, str, str] | None = values
        self._stack = ExitStack()
        self._page: PatPage | None = None
        self._owner = get_ident()
        self._worker: ThreadPoolExecutor | None = None
        self._blocked = False
        self._deposited = 0
        self._deposit_number = 0

    def __getstate__(self) -> None:
        raise TypeError("PAT clients cannot be serialized")

    def _run(self, action: Callable[[], _T], error: str | None = None) -> _T:
        # Keep browser calls, including startup and shutdown, on one thread.
        try:
            if self._worker:
                return self._worker.submit(action).result()
            return action()
        except Exception:
            if error is None:
                raise
        # Never chain a browser exception. It can include form values.
        raise PatError(error)

    def _login(self, page: PatPage) -> None:
        if self._credentials is None:
            raise PatError("Missing PAT credentials")
        with suppress(Exception):
            page.login(*self._credentials)
            return
        raise PatError(page.login_error)

    def __enter__(self: _PatClient) -> _PatClient:  # noqa: PYI019 (Python 3.10)
        if self._credentials is None:
            raise PatError("Use a new PatClient for each session")
        self._owner = get_ident()
        try:
            self._worker = _notebook_worker()
            page = self._run(
                lambda: PatPage(self._stack),
                "Cannot start PAT browser. Disable debugging and install keibascraper[pat] and Chromium",
            )
            self._run(lambda: self._login(page))
            self._stack.callback(page.logout)
            self._page = page
            return self
        except BaseException:
            self.close()
            raise
        finally:
            self._credentials = None

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        """Attempt logout, always discard the isolated browser session."""
        if self._page and self._owner != get_ident():
            raise PatError("Close PatClient on the thread that opened it")
        self._credentials = self._page = None
        # ExitStack runs every cleanup even if logout fails.
        with suppress(Exception):
            self._run(self._stack.close)
        if self._worker:
            self._worker.shutdown()
            self._worker = None

    def _active(self, *, writing: bool = False) -> PatPage:
        if not self._page or self._owner != get_ident():
            raise PatError("Use PatClient inside its with block on the same thread")
        if writing and self._blocked:
            raise PatError("Transactions disabled for this session. Check PAT history")
        return self._page

    def balance(self) -> int:
        """Displayed PAT purchase limit in yen, not the bank account balance."""
        page = self._active()
        return self._run(page.balance, "Cannot verify PAT purchase limit")

    def history(self) -> list[PatReceipt]:
        """Receipt summaries on the current PAT betting day's history screen."""
        page = self._active()
        return self._run(page.history, "Cannot verify PAT receipt history")

    def deposit(self, amount_yen: int) -> PatDeposit:
        """Request a real, fee-free transfer from the registered bank. Never retry unknown."""
        page = self._active(writing=True)
        if type(amount_yen) is not int or amount_yen < 100 or amount_yen % 100:
            raise ValueError("Expected whole units of 100 yen")
        if self._deposited + amount_yen > 5000:
            raise ValueError("PAT deposit limit is 5,000 yen per session")
        if self._deposit_number >= 2:
            raise PatError("No fee-free deposits left")
        self._blocked = True
        result = self._run(
            lambda: page.deposit(amount_yen, self._deposit_number),
            "Cannot verify a fee-free PAT deposit. Execution stopped before submission",
        )
        if result["status"] == "accepted":
            self._deposited += amount_yen
            self._deposit_number = result["deposit_number"]
            self._blocked = False
        return result

    @overload
    def purchase(self, order: PatOrder, /, *, confirm_before: datetime | None = None) -> PatPurchase: ...

    @overload
    def purchase(
        self, race_id: str, bets: list[PatBet], *, confirm_before: datetime | None = None
    ) -> PatPurchase: ...

    def purchase(
        self,
        race_id: str | PatOrder,
        bets: list[PatBet] | None = None,
        *,
        confirm_before: datetime | None = None,
    ) -> PatPurchase:
        """Submit a reviewed order or a new race and bet list. Never retry an unknown result."""
        page = self._active(writing=True)
        _timeout(confirm_before)
        if isinstance(race_id, PatOrder) and bets is None:
            draft = race_id
        elif isinstance(race_id, str) and bets is not None:
            draft = PatOrder(race_id, bets)
        else:
            raise ValueError("Pass a PatOrder or a race_id and a list of bets")
        order = draft._claim()
        self._run(
            lambda: _check_entry(order["race_id"]), "Cannot verify the current JRA entry for this race"
        )
        _timeout(confirm_before)
        # An incomplete cart or an uncertain receipt blocks all further writes.
        self._blocked = True
        self._run(
            lambda: page.prepare(order),
            "PAT order could not be verified. Purchase was not confirmed",
        )

        def submit() -> None:
            # An expired deadline is a known stop. Once the click starts any
            # exception leaves the result unknown, even a Playwright timeout.
            timeout = _timeout(confirm_before)
            with suppress(Exception):
                receipt = page.confirm(order, timeout=timeout)
                order["receipt_number"] = receipt
                order["status"] = "rejected" if receipt is None else "accepted"
                self._blocked = receipt is None

        self._run(submit)
        return order
