"""Static smoke test, run with mypy on Python 3.13."""

from datetime import datetime, time
from typing import assert_type

import keibascraper as ks


def public_api() -> None:
    ids = ks.race_list("2025", 6, day=1)
    assert_type(ids, list[str])
    rid = ids[0]
    assert_type(ks.load("entry", rid), ks.RaceData)
    assert_type(ks.load("result", rid), ks.RaceData)
    assert_type(ks.load("odds", rid), ks.OddsData)
    assert_type(ks.load("votes", rid), ks.VotesData)
    assert_type(ks.load("horse", "2022105102"), ks.HorseData)
    with ks.Client() as client:
        assert_type(client.race_list(2025, 6), list[str])
        race, rows = client.load("entry", rid)
        assert_type(rows[0]["sex"], str | None)
        assert_type(rows[0]["blinkers"], bool | None)
        assert_type(rows[0]["training_center"], str | None)
        assert_type(race["incidents"], list[str] | None)
        assert_type(rows[0]["pre_rating"], int | None)
        assert_type(rows[0]["rating"], int | None)
        assert_type(rows[0]["corner_positions"], list[ks.CornerPosition] | None)
        assert_type(race["prizes_man_yen"], list[ks.Prize] | None)
        assert_type(race["corner_order"], list[ks.CornerOrder] | None)
        result, _ = client.load("result", rid)
        odds = client.load("odds", rid, force_refresh=True)
        assert_type(odds["race_id"], str)
        assert_type(odds["source_time"], time | None)
        votes = client.load("votes", rid, force_refresh=True)
        assert_type(votes, ks.VotesData)
        assert_type(votes["win"][0]["amount_yen"], int | None)
        assert_type(votes["place"][0]["vote_share"], float | None)
        for payout in result["payouts"] or []:
            assert_type(votes[payout["bet_type"]][0], ks.Vote)
            row = odds[payout["bet_type"]][0]
            assert_type(row, ks.Odds)
            assert_type(row["numbers"], tuple[int, ...])
            assert_type(row["source_time"], time | None)
        horse, history = client.load("horse", "2022105102")
        assert_type(horse, ks.Horse)
        assert_type(horse["owner"], str | None)
        assert_type(horse["breeder"], str | None)
        assert_type(history, list[tuple[ks.Race, ks.Runner]])


def pat_api(
    subscriber_id: str,
    pin: str,
    pars_number: str,
    inet_id: str,
    race_id: str,
    deadline: datetime | None = None,
) -> None:
    with ks.PatClient(
        subscriber_id=subscriber_id, pin=pin, pars_number=pars_number, inet_id=inet_id
    ) as pat:
        assert_type(pat, ks.PatClient)
        assert_type(pat.balance(), int)
        receipts = pat.history()
        assert_type(receipts, list[ks.PatReceipt])
        assert_type(receipts[0]["received_at"], time)
        deposit = pat.deposit(1000)
        assert_type(deposit, ks.PatDeposit)
        assert_type(deposit["receipt_id"], str | None)
        assert_type(deposit["deposit_number"], int)
        bet = ks.PatBet(bet_type="win", numbers=(3,), amount_yen=100)
        preview = ks.PatOrder(race_id, [bet])
        assert_type(preview.bets, list[ks.PatBet])
        assert_type(preview.total_amount_yen, int)
        assert_type(preview.race_id, str)
        if deadline is not None:
            order = pat.purchase(preview, confirm_before=deadline)
        else:
            order = pat.purchase(race_id, [bet])
        assert_type(order, ks.PatPurchase)
        assert_type(order["receipt_number"], str | None)
        assert_type(order["bets"], list[ks.PatBet])
        assert_type(order["total_amount_yen"], int)
