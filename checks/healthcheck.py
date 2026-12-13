"""Small live JRA smoke test. Never imported by the library or the release gate."""

from datetime import timedelta
from typing import get_args

import keibascraper as ks
from keibascraper.jra import today

DERBY = "2025060105021211"


def check(client, day):
    if DERBY not in client.race_list(2025, 6, 1):
        raise ValueError("race_list did not include the 2025 Japanese Derby")
    race, runners = client.load("result", DERBY)
    if race["race_id"] != DERBY or not runners or not race["payouts"]:
        raise ValueError("Incomplete Derby result")
    winner = next((row["horse_id"] for row in runners if row["rank"] == 1), None)
    if not winner:
        raise ValueError("Missing winner's horse ID")
    horse, history = client.load("horse", winner)
    if not (horse["horse_id"] == winner and horse["sire_name"] and horse["dam_name"] and history):
        raise ValueError("Missing pedigree or history")
    odds = client.load("odds", DERBY)
    if odds["race_id"] != DERBY:
        raise ValueError("Unexpected Derby odds race ID")
    for market in get_args(ks.BetType):
        if not odds.get(market):
            raise ValueError(f"Missing Derby odds for {market}")
    print("OK: race_list, result, horse and all eight odds markets")

    # On Sundays use today's card. Otherwise look for the next Saturday.
    target = day if day.weekday() == 6 else day + timedelta(days=5 - day.weekday())
    try:
        ids = client.race_list(target.year, target.month, target.day)
        if not ids:
            print(f"SKIP: no published entries for {target}")
            return
        rid = ids[-1]
        entry, field = client.load("entry", rid)
    except ks.DataNotFoundError:
        print(f"SKIP: entries not available for {target}")
        return
    if entry["race_id"] != rid or not field or not any(row["horse_name"] for row in field):
        raise ValueError(f"Incomplete entry for {rid}")
    print(f"OK: entry for {rid}")


if __name__ == "__main__":
    with ks.Client(retries=1) as client:
        check(client, today())
