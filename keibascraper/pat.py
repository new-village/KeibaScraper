"""Single-use, synchronous 即PAT sessions. Only purchase() can commit an order."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import ExitStack, suppress
from datetime import datetime, timezone
from threading import get_ident
from typing import TypeVar, get_args

from . import jra
from ._pat_browser import PatPage
from .client import Client
from .errors import ParseError, PatError
from .parse import selection
from .records import BetType, PatBet, PatDeposit, PatPurchase, PatReceipt


def _bets(bets: list[PatBet]) -> list[PatBet]:
    if not isinstance(bets, list) or not 1 <= len(bets) <= 255:
        raise ValueError("Expected 1 to 255 PAT bets")
    checked: list[PatBet] = []
    seen: set[tuple[BetType, tuple[int, ...]]] = set()
    for bet in bets:
        if not isinstance(bet, dict) or bet.keys() != PatBet.__required_keys__:
            raise ValueError("Expected bet_type, numbers and amount_yen")
        kind, numbers, amount = bet["bet_type"], bet["numbers"], bet["amount_yen"]
        if type(kind) is not str or kind not in get_args(BetType):
            raise ValueError("Invalid PAT market")
        if type(amount) is not int or not 100 <= amount <= 999900 or amount % 100:
            raise ValueError("Expected 1 to 9999 whole units of 100 yen")
        if type(numbers) is not tuple or any(
            type(n) is not int or n > (8 if kind == "bracket" else 18) for n in numbers
        ):
            raise ValueError("Invalid PAT selection")
        try:
            numbers = selection(kind, numbers)
        except ParseError:
            raise ValueError("Invalid PAT selection") from None
        if (kind, numbers) in seen:
            raise ValueError("Duplicate PAT selection")
        seen.add((kind, numbers))
        checked.append(PatBet(bet_type=kind, numbers=numbers, amount_yen=amount))
    if sum(b["amount_yen"] for b in checked) > 1_000_000:
        raise ValueError("PAT total exceeds 1,000,000 yen per order")
    return checked


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _check_deadline(deadline: datetime | None) -> None:
    if deadline is not None:
        if not isinstance(deadline, datetime) or deadline.utcoffset() is None:
            raise ValueError("Expected an aware confirmation deadline")
        if _now() >= deadline:
            raise PatError("Confirmation deadline passed")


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


def _guard(message: str, action: Callable[[], _T]) -> _T:
    # Raise outside the handler. Browser exceptions may contain form values.
    with suppress(Exception):
        return action()
    raise PatError(message)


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
        self._blocked = False
        self._deposited = 0
        self._deposit_number = 0

    def __getstate__(self) -> None:
        raise TypeError("PAT clients cannot be serialized")

    def _login(self, page: PatPage) -> None:
        if self._credentials is None:
            raise PatError("Missing PAT credentials")
        # Discard the underlying browser exception and its form arguments.
        with suppress(Exception):
            page.login(*self._credentials)
            return
        raise PatError(page.login_error)

    def __enter__(self: _PatClient) -> _PatClient:  # noqa: PYI019 (Python 3.10)
        if self._credentials is None:
            raise PatError("Use a new PatClient for each session")
        self._owner = get_ident()
        try:
            page = _guard(
                "Cannot start PAT browser. Disable debugging and install keibascraper[pat] and Chromium",
                lambda: PatPage(self._stack),
            )
            self._login(page)
            self._page = page
        except BaseException:
            self.close()
            raise
        finally:
            self._credentials = None
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        """Attempt logout, always discard the isolated browser session."""
        self._credentials = None
        page, self._page = self._page, None
        try:
            if page:
                with suppress(Exception):
                    page.logout()
        finally:
            # Cleanup must not obscure a receipt or encourage a retry.
            with suppress(Exception):
                self._stack.close()

    def _active(self) -> PatPage:
        if not self._page or self._owner != get_ident():
            raise PatError("Use PatClient inside its with block on the same thread")
        return self._page

    def balance(self) -> int:
        """Displayed PAT purchase limit in yen, not the bank account balance."""
        page = self._active()
        return _guard("Cannot verify PAT purchase limit", page.balance)

    def history(self) -> list[PatReceipt]:
        """Receipt summaries on the current PAT betting day's history screen."""
        page = self._active()
        return _guard("Cannot verify PAT receipt history", page.history)

    def deposit(self, amount_yen: int) -> PatDeposit:
        """Request a real, fee-free transfer from the registered bank. Never retry unknown."""
        page = self._active()
        if self._blocked:
            raise PatError("Transactions disabled for this session. Check PAT history")
        if type(amount_yen) is not int or amount_yen < 100 or amount_yen % 100:
            raise ValueError("Expected whole units of 100 yen")
        if self._deposited + amount_yen > 5000:
            raise ValueError("PAT deposit limit is 5,000 yen per session")
        if self._deposit_number >= 2:
            raise PatError("No fee-free deposits left")
        self._blocked = True
        result = _guard(
            "Cannot verify a fee-free PAT deposit. Execution stopped before submission",
            lambda: page.deposit(amount_yen, self._deposit_number),
        )
        if result["status"] == "accepted":
            self._deposited += amount_yen
            self._deposit_number = result["deposit_number"]
            self._blocked = False
        return result

    def purchase(
        self, race_id: str, bets: list[PatBet], *, confirm_before: datetime | None = None
    ) -> PatPurchase:
        """Submit once. Never resubmit an unknown result without checking PAT."""
        page = self._active()
        if self._blocked:
            raise PatError("Purchases disabled for this session. Check PAT history")
        _check_deadline(confirm_before)
        jra.race_key(race_id)
        items = _bets(bets)
        total = sum(item["amount_yen"] for item in items)
        order = PatPurchase(
            race_id=race_id, bets=items, total_amount_yen=total, status="unknown", receipt_number=None
        )
        _guard("Cannot verify the current JRA entry for this race", lambda: _check_entry(race_id))
        # Never reuse a partially filled cart, or a session with an ambiguous outcome.
        self._blocked = True
        _guard(
            "PAT order could not be verified. Purchase was not confirmed", lambda: page.prepare(order)
        )
        _check_deadline(confirm_before)
        # Once confirmation starts any failure leaves the outcome unknown.
        with suppress(Exception):
            receipt = page.confirm(order, confirm_before=confirm_before)
            order["receipt_number"] = receipt
            order["status"] = "rejected" if receipt is None else "accepted"
            self._blocked = receipt is None
        return order
