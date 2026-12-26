"""Validate a PAT order without credentials, a browser or network access."""

from threading import Lock
from typing import get_args

from . import jra
from .errors import ParseError, PatError
from .parse import selection
from .records import BetType, PatBet, PatPurchase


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
    return checked


class PatOrder:
    """A local, single-use snapshot. Inspect it before calling pat.purchase(order)."""

    def __init__(self, race_id: str, bets: list[PatBet]) -> None:
        jra.race_key(race_id)
        self._race_id = race_id
        self._bets = _bets(bets)
        self._total = sum(b["amount_yen"] for b in self._bets)
        if self._total > 1_000_000:
            raise ValueError("PAT total exceeds 1,000,000 yen per order")
        self._used = Lock()

    @property
    def race_id(self) -> str:
        return self._race_id

    @property
    def bets(self) -> list[PatBet]:
        """Return a copy so edits cannot change the reviewed selections."""
        return [bet.copy() for bet in self._bets]

    @property
    def total_amount_yen(self) -> int:
        return self._total

    def __repr__(self) -> str:
        return (
            f"PatOrder(race_id={self.race_id!r}, bets={self.bets!r}, "
            f"total_amount_yen={self.total_amount_yen}, used={self._used.locked()})"
        )

    def _claim(self) -> PatPurchase:
        # Never release, even across sessions or after a lost response.
        if not self._used.acquire(blocking=False):
            raise PatError("This PAT order has already been used. Check PAT history")
        return PatPurchase(
            race_id=self.race_id,
            bets=self.bets,
            total_amount_yen=self.total_amount_yen,
            status="unknown",
            receipt_number=None,
        )
