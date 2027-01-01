"""Single-use, synchronous 即PAT sessions. Only purchase() can commit an order."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import ExitStack, suppress
from datetime import datetime, timezone
from threading import get_ident
from typing import TypeVar, overload

from ._pat_http import Desktop
from ._pat_order import PatOrder
from .errors import PatClosedError, PatError
from .records import PatBet, PatPurchase, PatReceipt


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _timeout(deadline: datetime | None) -> int | None:
    if deadline is None:
        return None
    if not isinstance(deadline, datetime) or deadline.utcoffset() is None:
        raise ValueError("Expected an aware confirmation deadline")
    remaining = int((deadline - _now()).total_seconds() * 1000)
    if remaining <= 0:
        raise PatError("Confirmation deadline passed")
    return min(remaining, 10_000)


_T = TypeVar("_T")
_PatClient = TypeVar("_PatClient", bound="PatClient")


class PatClient:
    """Use once in a with block. This development build disables live purchases."""

    def __init__(self, *, subscriber_id: str, pin: str, pars_number: str, inet_id: str) -> None:
        values = (subscriber_id, pin, pars_number, inet_id)
        patterns = (r"(?!55)[56][0-9]{7}", r"[0-9]{4}", r"[0-9]{4}", r"[a-hj-np-zA-HJ-NP-Z0-9]{8}")
        if not all(type(v) is str and re.fullmatch(p, v) for v, p in zip(values, patterns)):
            del subscriber_id, pin, pars_number, inet_id, values
            raise ValueError("Invalid PAT credential format")
        self._credentials: tuple[str, str, str, str] | None = values
        self._stack = ExitStack()
        self._page: Desktop | None = None
        self._owner = get_ident()
        self._blocked = False

    def __getstate__(self) -> None:
        raise TypeError("PAT clients cannot be serialized")

    @staticmethod
    def _run(action: Callable[[], _T], error: str | Callable[[], str]) -> _T:
        try:
            return action()
        except PatClosedError:
            failure: PatError = PatClosedError()
        except Exception:  # noqa: BLE001 - never expose HTTP exceptions or credentials
            failure = PatError(error() if callable(error) else error)
        # Raise outside the handler so the original traceback is not chained.
        raise failure

    def _connect(self) -> Desktop:
        return Desktop(self._stack)

    def _login(self, page: Desktop) -> None:
        def login() -> None:
            if self._credentials is None:
                raise PatError("Missing PAT credentials")
            page.login(*self._credentials)

        self._run(login, lambda: page.login_error)

    def __enter__(self: _PatClient) -> _PatClient:  # noqa: PYI019 (Python 3.10)
        if self._credentials is None:
            raise PatError("Use a new PatClient for each session")
        self._owner = get_ident()
        try:
            page = self._run(self._connect, "Cannot start PAT session. Disable debug logging")
            self._login(page)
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
        """Attempt logout, always discard the isolated HTTP session."""
        if self._page and self._owner != get_ident():
            raise PatError("Close PatClient on the thread that opened it")
        self._credentials = self._page = None
        # ExitStack runs every cleanup even if logout fails.
        with suppress(Exception):
            self._stack.close()

    def _active(self) -> Desktop:
        if not self._page or self._owner != get_ident():
            raise PatError("Use PatClient inside its with block on the same thread")
        return self._page

    def balance(self) -> int:
        """Displayed PAT purchase limit in yen, not the bank account balance."""
        page = self._active()
        return self._run(page.balance, "Cannot verify PAT purchase limit")

    def history(self) -> list[PatReceipt]:
        """Receipt summaries on the current PAT betting day's history screen."""
        page = self._active()
        return self._run(page.history, "Cannot verify PAT receipt history")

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
        page = self._active()
        if not page.can_submit:
            raise PatError("Live PAT purchases are disabled in this build")
        if self._blocked:
            raise PatError("Purchases disabled for this session. Check PAT history")
        _timeout(confirm_before)
        if isinstance(race_id, PatOrder) and bets is None:
            draft = race_id
        elif isinstance(race_id, str) and bets is not None:
            draft = PatOrder(race_id, bets)
        else:
            raise ValueError("Pass a PatOrder or a race_id and a list of bets")
        order = draft._claim()
        self._run(
            lambda: page.check_entry(order["race_id"]),
            "Cannot verify the current JRA entry for this race",
        )
        _timeout(confirm_before)
        # An incomplete cart or an uncertain receipt blocks further purchases.
        self._blocked = True
        self._run(
            lambda: page.prepare(order),
            "PAT order could not be verified. Purchase was not confirmed",
        )

        timeout = _timeout(confirm_before)
        # After submission starts an incomplete reply leaves the outcome unknown.
        with suppress(Exception):
            receipt = page.confirm(order, timeout=timeout)
            order["receipt_number"] = receipt
            order["status"] = "rejected" if receipt is None else "accepted"
            self._blocked = receipt is None
        return order
