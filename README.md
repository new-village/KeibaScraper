# Keiba Scraper

[![Test](https://github.com/new-village/keibascraper/actions/workflows/test.yaml/badge.svg?branch=main)](https://github.com/new-village/keibascraper/actions/workflows/test.yaml)
[![PyPI](https://badge.fury.io/py/keibascraper.svg)](https://badge.fury.io/py/keibascraper)

**keibascraper** is a Python library designed to parse data from [netkeiba.com](https://www.netkeiba.com/), a prominent Japanese horse racing website. It allows users to programmatically extract detailed information about races, entries, results, odds, and horses. Please note that depending on your usage, this may impose a significant load on netkeiba.com.


[日本語版 README](https://github.com/new-village/KeibaScraper/blob/v3.2.2/README.ja.md)

## Table of Contents

- [Features](#features)
- [Installation](#installation)
- [Dependencies](#dependencies)
- [Usage](#usage)
  - [Loading Entry Data (出走データ)](#loading-entry-data-出走データ)
  - [Loading Result Data (結果データ)](#loading-result-data-結果データ)
  - [Loading Odds Data (オッズデータ)](#loading-odds-data-オッズデータ)
  - [Loading Horse Data (血統データ/出走履歴データ)](#loading-horse-data-血統データ出走履歴データ)
  - [Reading records in 3.2.2](#reading-records-in-322)
  - [Bulk Data Loading](#bulk-data-loading)
  - [Reusing a client (3.2.1)](#reusing-a-client-321)
  - [SQLite tables and indexes](#sqlite-tables-and-indexes)
- [API Reference](#api-reference)
  - [`load` Function](#load-function)
  - [`race_list` Function](#race_list-function)
- [Configuration and errors in 3.2.0](#configuration-and-errors-in-320)
- [Contributing](#contributing)
- [License](#license)


## Features

- **Flexible Data Loading**: Supports loading of various data types such as race entries, results, odds, and horse information.
- **Configurable Parsing**: Utilizes JSON configuration files to define parsing rules, making it easy to adapt to changes in the source website.
- **Error Handling**: Provides robust error handling to manage network issues and data inconsistencies.
- **Caching**: Keeps validated rules in memory and optionally stores HTTP responses on disk through `Client`.

## Installation

keibascraper is available on PyPI and can be installed using pip:

```bash
$ python -m pip install keibascraper
```

GitHub Actions runs the test suite on Python 3.10 through 3.13.

## Dependencies

- [requests](https://pypi.org/project/requests/): For handling HTTP requests.
- [BeautifulSoup4](https://pypi.org/project/beautifulsoup4/): For parsing HTML content.
- [Soup Sieve](https://pypi.org/project/soupsieve/) for CSS selector validation.
- [curl_cffi](https://pypi.org/project/curl-cffi/) for HTTP sessions.
- [jq](https://pypi.org/project/jq/): For parsing JSON content using jq expressions.

## Usage

Pass IDs as strings to preserve leading zeros. A race or horse profile comes
back in a one-element list. Each row is a plain dictionary. The examples below
use the 2012 Arima Kinen and Gold Ship.

### Loading Entry Data (出走データ)

```python
import keibascraper as ks

races, entries = ks.load("entry", "201206050810")
print(races[0]["id"], races[0]["race_date"])  # 201206050810 2012-12-23
for runner in entries:
    print(runner["horse_number"], runner["horse_name"], runner["weight"])
```

A missing `weight` or `weight_diff` is `None`. A missing weight alone cannot
distinguish a pending announcement from a scratched runner or missing source data.

### Loading Result Data (結果データ)

```python
import keibascraper as ks

races, results = ks.load("result", "201206050810")
winner = next(row for row in results if row["rank"] == 1)
print(races[0]["id"], winner["horse_name"])  # 201206050810 ゴールドシップ
print(ks.normalize_race_name(races[0]["race_name"]))  # 有馬記念
```

### Loading Odds Data (オッズデータ)

```python
import keibascraper as ks

odds = ks.load("odds", "201206050810")
runner = next(row for row in odds if row["horse_number"] == 13)
print(runner["win"], runner["show_min"], runner["show_max"])  # 2.7 1.3 1.5
```

### Loading Horse Data (血統データ/出走履歴データ)

```python
import keibascraper as ks

horses, history = ks.load("horse", "2009102739")
print(horses[0]["id"], horses[0]["father_name"])  # 2009102739 ステイゴールド
print(history[0]["race_date"])  # 2015-12-27
```

### Reading records in 3.2.2

- Both `ks.load()` and `Client.load()` expose typed dictionary keys to editors.
  The return types are `(list[Race], list[Entry])`, `(list[Race], list[Result])`,
  `list[Odds]` or `(list[Horse], list[History])`. See the [column reference](https://github.com/new-village/KeibaScraper/blob/v3.2.2/Schema.md).
- Use `races[0]["id"]` to join on a runner's `race_id`. Use `horses[0]["id"]`
  to join on `horse_id`. Dates use `YYYY-MM-DD` and times such as `rap_time`
  and `diff_time` are in seconds.
- `race_name` preserves the source label. For display, `normalize_race_name()`
  removes a leading edition and a trailing grade, e.g. `第57回有馬記念(GI)`
  becomes `有馬記念`. The same name can refer to multiple races. Join by ID.
- Prize amounts use units of 10,000 yen. `max_prize` on the entry page is
  the first advertised base prize. On the result page it is the amount
  recorded for the winner. Keep these separate when building pre-race
  features. A missing runner prize still defaults to `0.0`.
- In 3.2.2, history uses the same surface labels as race records
  (`芝`, `ダート`, `障害`). This also changes abbreviated course strings such as
  `東京ダ1600` to `東京ダート1600`. Existing stored rows are unchanged.
- A runner's `id` combines the race ID and two-digit horse number. It can be
  `None` when a component is missing. Missing odds or a time difference
  without both finishing times are also `None`.

### Bulk Data Loading

`race_list(year, month)` expands each scheduled meeting day into candidate IDs
for races 1–12. A candidate may have no published result. Process one race at
a time to keep memory use bounded.

```python
import keibascraper as ks

with ks.Client() as client:
    for race_id in client.race_list(2025, 1):
        try:
            races, results = client.load("result", race_id)
        except ks.DataNotFoundError:
            print("No result", race_id)
            continue
        print(races[0]["id"], len(results))  # Save each race here.
```

### Reusing a client (3.2.1)

Use a `Client` for a sequence of lookups. It has the same return values as
`load()` and `race_list()`. The top-level functions still fetch fresh data with
their original request policy.

```python
import keibascraper as ks

with ks.Client(
    cache_dir="./keiba-cache",
    cache_ttl={"entry": 300, "history": 3600},
    interval=3.0,
    retries=2,
    timeout=20,
) as client:
    race_id = "202006030711"
    race, runners = client.load("result", race_id)
    same_race, same_runners = client.load("result", race_id)  # cached
    fresh_race, fresh_runners = client.load("result", race_id, force_refresh=True)
    race_ids = client.race_list(2020, 4)
```

Use one synchronous client per thread. It opens sessions lazily, keeps netkeiba
and Yahoo connections separate, and closes them and the cache on context exit.
If you create a client outside a `with` block, call `client.close()` when done.

#### Response cache

Disk caching is opt-in. Pass `cache_dir` to store successfully parsed response
text in `keibascraper.sqlite3` inside that directory. Cache hits are parsed again
with the installed rules and do not consume a request or incur a delay.

| `cache_ttl` key | Page | Default lifetime when enabled |
| --- | --- | --- |
| `entry` | Race card | 10 minutes |
| `result` | Race result | 30 days |
| `horse` | Pedigree | 30 days |
| `history` | Horse race history | 24 hours |
| `cal` | Monthly calendar | 24 hours |
| `odds` | Odds | Disabled |

Supply per-page lifetimes in seconds. Zero bypasses both reading and writing
for that type. Use a shorter lifetime or force a refresh for recent results
that may change. A horse lookup manages the pedigree and race history separately.
`force_refresh=True` bypasses reads on both `load` and `race_list`. Only a
successful fetch and parse replaces a saved page. Errors propagate to the caller.
An expired page is never served and is replaced on the next successful fetch.

```python
with ks.Client(cache_dir="./keiba-cache") as client:
    client.clear_cache("result", "202006030711")  # one race
    client.clear_cache("cal", "2020-04")           # one month (YYYY-MM)
    client.clear_cache("horse", "1994108729")     # pedigree and history
    client.clear_cache("entry")                    # all race cards
    # client.clear_cache()                         # all cached responses
```

`clear_cache` returns the number of deleted pages. It leaves other files in
the directory untouched. Cache storage failures raise `ks.CacheError`.

#### Request policy

- `interval` defaults to 2.5 seconds between request starts across the client,
  including retries. The first request starts immediately.
- `timeout` defaults to 20 seconds per attempt.
- `retries` defaults to 2 additional attempts. Set it to 0 to disable retries.
  Timeouts, transient connection errors and HTTP 408, 429, 500, 502, 503 and
  504 are retried. The delay doubles from 1 second up to 32 seconds, respecting
  longer `Retry-After` values and the configured interval. Permanent errors
  such as HTTP 403, certificate errors and parse failures are not retried.
  Exhausted requests raise `ks.FetchError` with the original cause.

### SQLite tables and indexes

`create_table_sql()` and `create_index_sql()` return SQL strings. For example,
the first two entry columns are `race_id TEXT` and `bracket INTEGER`.

```python
import sqlite3
import keibascraper as ks

connection = sqlite3.connect(":memory:")
for table in ("entry", "result", "history"):
    connection.execute(ks.create_table_sql(table))
    connection.executescript(ks.create_index_sql(table))
connection.close()
```

As of 3.1.7, index names include the table name (e.g. `idx_result_race_id`).
Upgrading the package leaves existing databases unchanged. If you used older versions,
check for equivalent indexes named `race_id` or `horse_id` before adding new ones.

## API Reference

### `load` Function

```python
keibascraper.load(data_type, entity_id)
```

- **Description**: Loads data from netkeiba.com based on the specified data type and entity ID.
- **Parameters**:
  - `data_type` (str): Type of data to load. Supported types are `'entry'`, `'result'`, `'odds'`, and `'horse'`.
  - `entity_id` (str): Identifier for the data entity (e.g., race ID, horse ID).
- **Returns**:
  - For `'entry'` and `'result'`: Returns a list of `[{race}]` and list of `[{entry1}, {entry2}...]`.
  - For `'odds'`: Returns a list of `[{odds1}, {odds2}...]`.
  - For `'horse'`: Returns a list of `[{horse}]` and list of `[{result1}, {result2}...]`.
- **Raises**:
  - `ValueError`: If an unsupported data type is provided.
  - `RuntimeError`: If data loading or parsing fails.

### `race_list` Function

```python
keibascraper.race_list(year, month)
```

- **Description**: Retrieves a list of race IDs for the specified year and month.
- **Parameters**:
  - `year` (int): The target year.
  - `month` (int): The target month.
- **Returns**:
  - A list of race IDs (list).


## Configuration and errors in 3.2.0

Each JSON file under `keibascraper/config/` defines one response or table.
The loader validates a definition on first use and caches it. To check an edited
definition from a source checkout without making a network request, run

```python
import json
from pathlib import Path
import keibascraper as ks

path = Path("keibascraper/config/race.json")
ks.validate_config(json.loads(path.read_text(encoding="utf-8")), path.stem)
```

Validation checks selector syntax, regular expressions, function names and
arguments, column references and constraints. It raises `ConfigError` on failure.
It does not install a new definition or verify a live page.

For a single HTML source use `selector` with an optional `attribute` such as
`href`, `title` or `text` (the default). Use `sources` for ordered alternatives.
The weather rule can read an icon label, its title or older inline text.

```json
{
  "col_name": "weather",
  "var_type": "text",
  "sources": [
    {"selector": "div.RaceData01 .Icon_Weather", "attribute": "aria-label"},
    {"selector": "div.RaceData01 .Icon_Weather", "attribute": "title"},
    {"selector": "div.RaceData01", "attribute": "text"}
  ],
  "reg": "晴|曇|小雨|雨|小雪|雪",
  "nullable": true,
  "allowed_values": ["晴", "曇", "小雨", "雨", "小雪", "雪"]
}
```

The parser uses the first nonempty source that passes extraction and conversion.
The existing single-selector and registered `pre_func` rules remain supported.
For derived columns, `post_func` can reference the current column and earlier columns.

| Column option | Effect |
| --- | --- |
| `description` | Documents the column without changing the returned record. |
| `default` | Replaces a missing value after conversion. Zero is preserved. |
| `nullable` | Defaults to true. False rejects missing values and adds SQL `NOT NULL`. |
| `allowed_values` | Restricts non-null values after conversion and defaults. |
| `primary_key` | Marks the SQLite primary key. Defaults to true for `id`. |
| `db_index` | Includes the column in `create_index_sql()`. |

Existing databases are unchanged. This version also keeps the full `稍重`
condition when present and returns `None` for an incomplete course.

### Handling failures

All scraper exceptions inherit from `KeibaScraperError` and `RuntimeError`.
Catch the more specific exceptions first.

```python
try:
    race, results = ks.load("result", "202006030711")
except ks.DataNotFoundError:
    print("No result for this race")
except ks.FetchError as exc:
    print("Request failed", exc)
except ks.ValidationError as exc:
    print("Column constraint failed", exc)
except ks.ParseError as exc:
    print("Could not parse the response", exc)
except ks.ConfigError as exc:
    print("Check the JSON definition", exc)
```

`DataNotFoundError` and `ValidationError` are subclasses of `ParseError`.
Unsupported types passed to `load()` still raise `ValueError`.
Calling `create_table_sql()` without a data type now raises `ValueError`
instead of exiting the Python process.

### Testing

Run `python -m unittest` for offline checks, including small synthetic HTML
and JSON fixtures for all loaders and in-memory SQLite tests. The default CI
job runs these checks. Python 3.13 also checks the API with mypy and requires
at least 90% combined statement and branch coverage. Download the
`offline-coverage` artifact for line-level details. To include network-dependent tests, run
`KEIBASCRAPER_LIVE_TESTS=1 python -m unittest` from the repository root.

## Contributing

Contributions are welcome! If you have suggestions or find bugs, please open an issue or submit a pull request on the [GitHub repository](https://github.com/new-village/keibascraper).

When contributing, please follow these guidelines:

- **Coding Standards**: Follow PEP 8 style guidelines.
- **Testing**: Ensure that your code passes existing tests and add new tests for your changes.
- **Documentation**: Update documentation and docstrings as needed.


## License

This project is licensed under the terms of the Apache-2.0 license. See the [LICENSE](https://github.com/new-village/keibascraper/blob/main/LICENSE) file for details.


**Disclaimer**: This library is intended for personal use and educational purposes. Scraping data from websites may violate their terms of service. Please ensure that you comply with netkeiba.com's terms and conditions when using this library.
