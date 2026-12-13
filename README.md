# KeibaScraper 4

[![CI](https://github.com/new-village/KeibaScraper/actions/workflows/ci.yaml/badge.svg?branch=main)](https://github.com/new-village/KeibaScraper/actions/workflows/ci.yaml)
[![PyPI](https://img.shields.io/pypi/v/keibascraper)](https://pypi.org/project/keibascraper/)

[日本語](./README.ja.md) · [Record reference](./Schema.md) · [Development and releases](./CONTRIBUTING.md)

KeibaScraper reads race and horse data from [JRA](https://jra.jp/) into typed Python dictionaries. Version 4 requires Python 3.10+ and uses JRA exclusively. Version 4 breaks compatibility with v3. Replace 12-digit race IDs with new 16-digit IDs that include the race date. Use `load("horse", horse_id)` to get both pedigree and history. Support for netkeiba and SQL generation has been removed.

## Installation

```bash
python -m pip install --upgrade "keibascraper>=4,<5"
```

## Find races and fetch results

Use a 16-digit string combining the date (YYYYMMDD), track code, meeting number, meeting day and race number (two digits each). You can use the ID directly without calling `race_list` first. A date returns only the published race IDs for that day across all JRA tracks. No meeting or unpublished entries give `[]`.

```python
import keibascraper as ks

ids = ks.race_list(2025, 6, 1)
race_id = "2025060105021211"
race, runners = ks.load("result", race_id)
print(race["race_date"], race["race_name"])
for row in runners:
    print(row["horse_id"], row["horse_name"], row["rank"])
```

A month returns **candidates** for races 1–12 per published meeting day. Fetch and process one race at a time. If a meeting moves to another date, get new IDs for that date.

```python
import keibascraper as ks

with ks.Client() as client:
    for race_id in client.race_list(2025, 6):
        try:
            race, runners = client.load("result", race_id)
        except ks.DataNotFoundError:
            continue
        print(race_id, race["race_name"], len(runners))
```

## Weekend entries and updates

The JRA Grade 1 entry lists a horse’s pre-race best as `pre_rating`. The `rating` in results and horse history measures performance in that race. Both fields are `None` when unavailable.

`entry` and `result` both return `(Race, list[Runner])`. Every field is present. Unpublished values such as body weight are `None`. Call `load("entry", race_id)` again for the latest display. Past entries can expire. Match runners by non-null race and horse IDs, since order and popularity can change.

```python
from datetime import datetime, timedelta, timezone

import keibascraper as ks

today = datetime.now(timezone(timedelta(hours=9))).date()
saturday = today + timedelta(days=5 - today.weekday())
with ks.Client() as client:
    for day in (saturday, saturday + timedelta(days=1)):
        if day < today:
            continue
        for race_id in client.race_list(day.year, day.month, day.day):
            try:
                race, runners = client.load("entry", race_id)
            except ks.DataNotFoundError:
                continue
            for row in runners:
                print(race_id, row["horse_id"], row["weight"])
```

## Pedigree and starts

**Runner fields removed** — Read `owner` and `breeder` from the current `Horse` profile. The owner may have changed since the race. History no longer returns `opponent_name`. Use `load("result", race_id)` for other runners when a JRA result is available.

Pass a 10-digit `horse_id` from a runner when available. Keep each history pair together. Local and overseas races can have `race_id=None`. JRA's published history can have fewer fields than the full result. Current profile fields never fill gaps in past starts.

```python
import keibascraper as ks

horse, history = ks.load("horse", "2022105102")
print(horse["horse_name"], horse["sire_name"], horse["dam_name"])
for race, row in history:
    print(race["race_date"], race["place"], row["rank"])
```

## All eight markets

One call starts seven requests together. Win and place share a page. The market keys are `win`, `place`, `bracket`, `quinella`, `wide`, `exacta`, `trio` and `trifecta`. Unoffered markets have empty lists. A failed page fails the entire call.

`odds["race_id"]` is the common race ID, even before betting opens. `odds["source_time"]` is the most frequent update time across all rows. Each timed row counts once. Ties go to the first time in the market order above. If final odds have no update times, the snapshot uses the race start time shown by JRA. It returns `None` before betting opens or when neither time is available. To iterate over just the eight markets, use `typing.get_args(ks.BetType)`.

Each row has a `numbers` tuple, the same as a payout. Place and wide use `odds_min` and `odds_max`. Other markets use `odds`. Each row’s `source_time` is JRA's update time as a naive `datetime.time` (JST), or `None` for final odds without a time. Record your own observation date if comparing snapshots.

```python
import keibascraper as ks

race_id = "2025060105021211"
odds = ks.load("odds", race_id)
print(odds["race_id"], odds["source_time"])
for row in odds["trifecta"][:3]:
    print(row["numbers"], row["odds"], row["source_time"])

race, _ = ks.load("result", race_id)
for payout in race["payouts"] or []:
    market = payout["bet_type"]
    match = next((row for row in odds[market] if row["numbers"] == payout["numbers"]), None)
    print(market, payout["numbers"], match, payout["payout_yen"])
```

## Requests and errors

Use one `Client` per thread for repeated calls. Respect JRA's usage conditions and limit traffic. Defaults are `interval=2.5` seconds between request starts (one slot per odds batch), `timeout=20` and `retries=2` for transient failures. One-off calls create a new client each time.

Storage is off by default. With `Client(cache_dir=".cache")`, results and horses last 30 days, completed calendar periods one day. Entries always bypass storage. Odds are live unless you set `cache_ttl={"odds": 60}` in seconds. `force_refresh=True` on client methods refreshes the entire requested dataset. `client.clear_cache()` removes stored records.

- `ValueError` indicates invalid input.
- `DataNotFoundError` includes `data_type` and `entity_id` for unavailable data.
- `FetchError`, `ParseError` and `CacheError` distinguish transport, page and storage failures. Library errors inherit from `KeibaScraperError`.

## Offline development checks

Run these commands from the repository root with Python 3.13. CI tests Python 3.13, 3.14 and 3.15. It runs branch coverage and strict type checks on Python 3.13.

```bash
python -m pip install -e .
python -m unittest
python -m pip install -r checks/requirements.txt
python -m ruff check .
python -m ruff format --check .
python -m checks.readme
python -m unittest discover -s checks
python -m mypy --strict keibascraper checks/typing_api.py
python -m checks.schema_docs
python -m coverage run --branch --source=keibascraper -m unittest
python -m coverage report --fail-under=90
```

## License

[Apache-2.0](./LICENSE)
