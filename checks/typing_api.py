"""Run with mypy on Python 3.13. The examples never make requests."""

from typing import Optional, assert_type

import keibascraper as ks


def check_api(race_id: str, horse_id: str, client: ks.Client) -> None:
    assert_type(ks.race_list(2025, 1), list[str])
    assert_type(client.race_list("2025", "01"), list[str])
    for load in (ks.load, client.load):
        races, entries = load("entry", race_id)
        assert_type(races[0], ks.Race)
        assert_type(entries[0], ks.Entry)
        assert_type(entries[0]["weight"], Optional[int])
        assert_type(load("result", race_id)[1][0], ks.Result)
        assert_type(load("odds", race_id)[0], ks.Odds)
        horses, history = load("horse", horse_id)
        assert_type(horses[0], ks.Horse)
        assert_type(history[0], ks.History)
    assert_type(client.load("odds", race_id, force_refresh=True)[0]["win"], Optional[float])
