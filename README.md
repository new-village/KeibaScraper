# KeibaScraper 4

[![CI](https://github.com/new-village/KeibaScraper/actions/workflows/ci.yaml/badge.svg?branch=main)](https://github.com/new-village/KeibaScraper/actions/workflows/ci.yaml)
[![PyPI](https://img.shields.io/pypi/v/keibascraper)](https://pypi.org/project/keibascraper/)

[日本語](./README.ja.md) · [Record reference](./Schema.md) · [Design](./docs/architecture.md) · [Development and releases](./CONTRIBUTING.md)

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
    print(row["horse_id"], row["horse_name"], row["rank"], row["blinkers"])
for note in race["incidents"] or []:
    print(note)
```

Monthly and daily queries use the race numbers on JRA's selection pages. A monthly query makes one additional request per listed meeting day at each track. It skips races removed from the list and preserves the original numbers of later races. If a meeting moves to another date, get new IDs for that date. A direct result request raises `DataNotFoundError` when JRA explicitly reports no information for that race.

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

These fields come from the same pages and require no extra requests.

| Field | Value |
|---|---|
| `Runner.blinkers` | `True` if JRA shows the blinkers marker for this start, `False` if the marker is absent, or `None` if the display cell is missing. |
| `Runner.training_center` | The affiliation shown next to the trainer on the entry, such as `美浦` (Miho) or `栗東` (Ritto). Returns `None` when omitted, as on most results. |
| `Race.incidents` | Japanese notes under 競走中の出来事等 on the result page, one string per item in display order. Returns `None` on entries and when no notes are published. |

All three fields are `None` in starts returned by `load("horse", horse_id)`. Save the entry if you need the trainer’s affiliation later.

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
                print(race_id, row["horse_id"], row["weight"], row["training_center"], row["blinkers"])
```

## Pedigree and starts

**Runner fields removed** — Read `owner` and `breeder` from the current `Horse` profile. The owner may have changed since the race. History no longer returns `opponent_name`. Use `load("result", race_id)` for other runners when a JRA result is available.

Pass a 10-digit `horse_id` from a runner when available. If JRA shows no starts for a horse before its debut, `load("horse", horse_id)` returns the profile and pedigree with an empty history list (`[]`). Keep each history pair together. JRA's published history can have fewer fields than the full result. Current profile fields never fill gaps in past starts.

When a start has no JRA result link, as often happens for local and overseas races, both `Race` and `Runner` get the same **synthetic race ID**. For example, `20260522XLW5Q23W` identifies the Sonoda history row for 3歳C1二 on May 22, 2026. The ninth character is `X`. If the date is also missing, both IDs remain `None`. Only 16-digit JRA IDs work with `entry`, `result`, `odds` and `votes`.

The ID depends on the date, venue, race name, surface and distance. Different horses with the same five values get the same ID. Separate races can share those values, especially when JRA abbreviates names. Check for ambiguity before merging records. See the [ID format](./Schema.md#synthetic-race-ids).

```python
import keibascraper as ks

horse, history = ks.load("horse", "2022105102")
print(horse["horse_name"], horse["sire_name"], horse["dam_name"])
for race, row in history:
    print(race["race_id"], race["race_date"], race["place"], row["rank"])
```

## All eight markets

One call starts seven requests together. Win and place share a page. The market keys are `win`, `place`, `bracket`, `quinella`, `wide`, `exacta`, `trio` and `trifecta`. Unoffered markets have empty lists. A failed page fails the entire call.

`odds["race_id"]` is the common race ID, even before betting opens. Use `typing.get_args(ks.BetType)` to iterate over the eight markets. Each row has a `numbers` tuple, the same as a payout. Place and wide use `odds_min` and `odds_max`. Other markets use `odds`.

### Sorting odds by time

`source_time` is a time of day in Japan (a naive `datetime.time`). Sort by this field within each race, market and selection.

| Stage | Each row in `Odds` | Snapshot in `OddsData` |
|---|---|---|
| Before betting opens | No rows | `None` |
| Advance odds, before race day | `00:00` | `00:00` |
| Live odds on race day | JRA update time | Most frequent row time |
| Final odds | Race start time | Race start time |

For live odds, the scraper compares the displayed update date with the first eight digits of the race ID. A different date or a previous-day label yields `00:00`. When only a clock is shown, the scraper uses the original fetch date in Japan, including for cached pages.

The snapshot counts one vote per selection across all markets, including `00:00`. It ignores `None` and breaks ties in the market order above. If no page shows the race start time, final rows have `None`. A snapshot with no usable times also has `None`.

### Recording when you collected the odds

Several snapshots can share the same `source_time`, especially before race day. The start time used for final odds does not tell you when JRA published them. Record one timezone-aware `collected_at` per snapshot, immediately after all eight markets return. The example uses `force_refresh=True` so the timestamp reflects a fresh fetch even if you enable odds caching.

This example also compares final odds with payouts. Before the race, omit the `result` call and the payout loop.

```python
from datetime import datetime
from zoneinfo import ZoneInfo

import keibascraper as ks

race_id = "2025060105021211"
with ks.Client() as client:
    odds = client.load("odds", race_id, force_refresh=True)
    observation = {"collected_at": datetime.now(ZoneInfo("Asia/Tokyo")), "odds": odds}
    race, _ = client.load("result", race_id)

print(odds["race_id"], odds["source_time"], observation["collected_at"])
for row in odds["trifecta"][:3]:
    print(row["numbers"], row["odds"], row["source_time"])

for payout in race["payouts"] or []:
    market = payout["bet_type"]
    match = next((row for row in odds[market] if row["numbers"] == payout["numbers"]), None)
    print(market, payout["numbers"], match, payout["payout_yen"])
```

## Final ticket counts

`ks.load("votes", race_id)` reads the [JRA ticket report](https://www.jra.go.jp/datafile/seiseki/report/) using the bundled dependency `pypdf`. JRA publishes the PDF the day after racing and normally keeps it online for 60 days. Use these final counts for historical analysis. They have no `source_time` and are unavailable before the race.

`VotesData` contains `race_id` and the same eight market lists as `OddsData`. An unavailable market such as bracket bets in a small field returns `[]`. Join each [Vote](./Schema.md#vote) to odds or payouts by `race_id`, market and `numbers`.

- `votes` counts 100-yen units. `amount_yen` is that count times 100. Parenthesized counts are refunds (`refunded=True`). A dash gives `None` for both fields and `refunded=False`.
- `total_votes` repeats the market total excluding refunds. `vote_share` is the selection's fraction of that total (0–1). Refunds and dashes have no share. Zero votes have a share of `0.0`.
- `popularity` ranks positive, non-refunded counts in descending order with ties (1, 2, 2, 4). Other rows have `None`. `is_winner` marks each winning selection, including ties.

This example prints the win counts for last Sunday's winners. A single `Client` reuses the most recently parsed PDF for one track and date. Sorting IDs groups races by report. A missing report raises `DataNotFoundError`. Invalid selections or inconsistent totals raise `ParseError`.

```python
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import keibascraper as ks

today = datetime.now(ZoneInfo("Asia/Tokyo")).date()
sunday = today - timedelta(days=today.weekday() + 1)
with ks.Client() as client:
    for race_id in sorted(client.race_list(sunday.year, sunday.month, sunday.day)):
        try:
            data = client.load("votes", race_id)
        except ks.DataNotFoundError:
            continue
        for row in data["win"]:
            if row["is_winner"]:
                print(race_id, row["numbers"], row["votes"], row["vote_share"])
```

## Optional 即PAT client

**`purchase()` places a real order. Accepted purchases cannot be cancelled or changed.** The example only defines functions and selections. Calling `submit_order` submits the order without another interactive prompt.

This client targets regular JRA desktop betting and registered-bank deposits for members aged 20 or older acting on their own behalf. Read the [即PAT agreement](https://www.jra.go.jp/dento/soku/pdf/yakujo_soku.pdf) and [restrictions](https://www.jra.go.jp/dento/soku/instructions/kinshi.html). Proxy betting, commercial use and sharing PAT data with third parties are prohibited. JRA does not guarantee orders placed through linked apps. Testing used the [guide](https://www.jra.go.jp/dento/soku/instructions/guide.html) and [official demo](https://jra.jp/IPAT_TAIKEN/index.html). The demo excludes deposits, so transfer tests use a synthetic screen based on page 28 of the PC guide.

During development on macOS, we logged in to the live desktop site once manually in Chrome and once with `PatClient`. The client used a fresh Chromium session with saved login details disabled and verified the regular betting button and purchase limit. In a Linux cloud environment, PAT requested re-entry of the member details. The cause is still unknown. We did not submit any deposits or orders on the live site.

```bash
python -m pip install "keibascraper[pat]>=4.3,<5"
python -m playwright install chromium
```

```python
import keibascraper as ks


def account_summary(credentials: dict[str, str]) -> tuple[int, list[ks.PatReceipt]]:
    with ks.PatClient(**credentials) as pat:
        return pat.balance(), pat.history()


def submit_order(credentials: dict[str, str], race_id: str, bets: list[ks.PatBet]) -> ks.PatPurchase:
    with ks.PatClient(**credentials) as pat:
        return pat.purchase(race_id, bets)


bets = [
    ks.PatBet(bet_type="win", numbers=(3,), amount_yen=100),
    ks.PatBet(bet_type="exacta", numbers=(6, 3), amount_yen=200),
]
```

Supply `credentials` from your own secret store. Pass all four values as ASCII strings to preserve leading zeros.

| Key | Value |
|---|---|
| `subscriber_id` | Eight digits starting with 5 or 6, excluding 55 (即PAT only) |
| `pin` | Four digits |
| `pars_number` | Four-digit P-ARS number |
| `inet_id` | Eight alphanumeric characters excluding I and O |

Entering the context logs in through a dedicated Chromium instance. Exiting attempts logout and discards the session. Use each instance once on a single thread. Credentials and cookies are neither persisted nor shared with the public `Client`. Disable browser debug output. The caller manages secrets, betting decisions, funds and history storage. The client keeps the PAT PIN in memory for deposit authorization during the session and releases its reference at logout.

The client enables JavaScript and sets a 1280×900 viewport to meet [JRA’s recommended resolution](https://www.jra.go.jp/dento/dousa.html). If the browser reports that cookies are disabled, login stops before entering credentials. The client keeps the option to remember login details off. JRA does not list Chromium on Linux among its tested environments.

Login errors (`PatError`) distinguish unverified inputs, an unverified submit action, no observed navigation after the click and an unverified menu after navigation. A `re-entry` error identifies the stage and whether the request appeared in a `browser alert` or in `page text`.

- `re-entry of member details` means the message names the subscriber ID, PIN and P-ARS number together. It does not identify the cause or a specific field. Stop and privately check the values and their mapping. Both `pin` and `pars_number` have four digits, so swapping them passes format validation.
- `after a background POST response` indicates that a background POST received a response on the member screen. Even HTTP 200 can accompany a request to re-enter information.
- If the site warns about repeated PIN errors, access may be temporarily suspended. Follow [JRA’s instructions](https://www.jra.go.jp/faq/pop04/1_4.html).

The client stops on browser dialogs during login, agreements and messages requiring personal review. It never accepts terms or repeats authentication. It checks both the regular betting button and the purchase limit before returning a session. When reporting a failure, share only the fixed error message. Keep alert text, credentials, cookies and request data private.

- `balance()` returns the displayed purchase limit in whole yen.
- `history()` lists the current betting day's receipt categories, numbers and times. Check the official screen for individual selections. When we replayed the official demo, the list stayed the same after a simulated order, so we could not verify that new receipts appear in the history.
- `purchase(race_id, bets)` takes 1–255 distinct bets on one JRA race today or tomorrow in Japan. All eight markets use the same `bet_type` and `numbers` as odds. Bracket bets use frame numbers. Exacta and trifecta preserve order. Other selections are sorted. Each stake is 100–999,900 yen in multiples of 100. The order limit is 1,000,000 yen.
- Optional keyword `confirm_before` takes a timezone-aware datetime. The client checks the deadline before preparation and again before confirmation, and bounds the final click timeout. This cannot guarantee when JRA receives the order. Never retry an uncertain submission.
- The client checks the 16-digit ID against the public entry, then verifies the venue, weekday, race number, markets, selections, stakes and total on PAT. Invalid arguments raise `ValueError`. Login or pre-confirmation verification failures raise `PatError`. A mismatch stops confirmation.

`PatPurchase` includes the requested bets and total. `accepted` means the receipt and its details were verified. `rejected` means PAT explicitly refused the whole order. Otherwise the result is `unknown`. Only an accepted order has a `receipt_number`. The client never retries authentication or confirmation. A failed cart or missing acceptance blocks further purchases in that session. **An `unknown` purchase may have succeeded. Do not resubmit. Check the official betting history as [JRA advises](https://www.jra.go.jp/faq/pop04/1_5.html).** Separate sessions cannot detect duplicate submissions.

### Registered-bank deposits

**Calling `pat.deposit(1000)` requests a real 1,000 yen transfer from the registered bank to 即PAT.** Login and purchase never initiate deposits. Pay-easy deposits and withdrawals are unsupported.

- `amount_yen` is a positive integer in multiples of 100. The library limits deposits to 5,000 yen per session. It cannot track funds across sessions.
- Following [JRA's fee guidance](https://www.jra.go.jp/faq/pop04/1_37.html), the client only proceeds when PAT identifies this as the first or second deposit. Overnight deposits count toward the next betting day. Unverifiable counts or amounts raise `PatError` before execution.
- An `accepted` result in `PatDeposit` confirms receipt of the instruction. The bank may still be processing it. Check the purchase limit on PAT. For `unknown`, check the official transfer history (入出金履歴照会) without resubmitting. A failed verification or unknown outcome blocks deposits and purchases in the same session.

## Requests and errors

### Request spacing and retries

Reuse one `Client` per thread when fetching multiple races. Respect JRA's usage conditions and limit traffic. By default, the client spaces request starts at least 2.5 seconds apart (`interval=2.5`). The seven requests for an odds snapshot start together and count as one batch. No extra `sleep` is needed in a loop using the same client. Separate calls to `ks.load` or `ks.race_list` create new clients and do not share this interval.

The default timeout is 20 seconds (`timeout=20`). The client retries up to twice (`retries=2`) on timeouts, connection errors other than SSL errors, and HTTP 408, 429, 500, 502, 503 or 504. Exponential backoff starts at 1 second and doubles up to 32 seconds. The client waits longer when required by `Retry-After` or the request interval.

### Reusing cached pages

Disk caching is off by default. Set `cache_dir` to reuse data across runs. In the example below, the second call parses the cached result page without contacting JRA.

```python
import keibascraper as ks

race_id = "2025060105021211"
with ks.Client(cache_dir=".cache") as client:
    race, runners = client.load("result", race_id)
    cached_race, cached_runners = client.load("result", race_id)
```

SQLite stores the latest successfully parsed HTML or PDF and its save time for each data type and ID. The current parser runs again on each cache hit. A refresh replaces the previous copy. Pages that fail to parse are never saved.

- Results, horse pages and ticket reports are reusable for 30 days. Race ID lists for completed days and months are reusable for one day.
- To clear a whole ticket report, use `client.clear_cache("votes", race_id)` with any race from that report. Set `cache_ttl={"votes": 0}` to disable both in-memory and disk reuse for tickets.
- Entries always bypass the cache. To cache odds for 60 seconds, pass `cache_ttl={"odds": 60}` alongside `cache_dir`.
- Pass `force_refresh=True` to a client method to fetch fresh data. Use `client.clear_cache()` to delete all cached records.

### Exceptions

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
