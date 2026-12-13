# Keiba Scraper

[![Test](https://github.com/new-village/keibascraper/actions/workflows/test.yaml/badge.svg?branch=main)](https://github.com/new-village/keibascraper/actions/workflows/test.yaml)
[![PyPI](https://badge.fury.io/py/keibascraper.svg)](https://badge.fury.io/py/keibascraper)

**keibascraper** は、日本の競馬情報サイト [netkeiba.com](https://www.netkeiba.com/) のデータを解析する Python ライブラリです。レース情報、出馬表、レース結果、オッズ、競走馬の詳細をプログラムから取得できます。使い方によっては netkeiba.com に大きな負荷がかかるため、ご注意ください。

[English README](README.md)

## 目次

- [主な機能](#主な機能)
- [インストール](#インストール)
- [依存パッケージ](#依存パッケージ)
- [使い方](#使い方)
  - [出馬表の取得](#出馬表の取得)
  - [レース結果の取得](#レース結果の取得)
  - [オッズの取得](#オッズの取得)
  - [血統と競走履歴の取得](#血統と競走履歴の取得)
  - [データの読み方（3.2.2）](#データの読み方322)
  - [複数レースの一括取得](#複数レースの一括取得)
  - [クライアントの再利用（3.2.1）](#クライアントの再利用321)
  - [SQLite のテーブルとインデックス](#sqlite-のテーブルとインデックス)
- [API リファレンス](#api-リファレンス)
  - [`load` 関数](#load-関数)
  - [`race_list` 関数](#race_list-関数)
- [設定とエラー処理（3.2.0）](#設定とエラー処理320)
- [開発への参加](#開発への参加)
- [ライセンス](#ライセンス)

## 主な機能

- **データ取得**　出馬表、レース結果、オッズ、競走馬情報などを取得できます。
- **解析ルールの設定**　JSON ファイルに解析ルールを定義するため、取得元のサイトの変更に対応しやすくなっています。
- **エラー処理**　通信障害やデータの不整合など、原因に応じて処理を分けられます。
- **キャッシュ**　検証済みのルールをメモリに保持します。`Client` を使うと、必要に応じて HTTP レスポンスをディスクにも保存できます。

## インストール

PyPI で公開している keibascraper は、pip でインストールできます。

```bash
$ python -m pip install keibascraper
```

GitHub Actions では Python 3.10〜3.13 でテストを実行しています。

## 依存パッケージ

- [requests](https://pypi.org/project/requests/) で HTTP リクエストを送信します。
- [BeautifulSoup4](https://pypi.org/project/beautifulsoup4/) で HTML を解析します。
- [Soup Sieve](https://pypi.org/project/soupsieve/) で CSS セレクタを検証します。
- [curl_cffi](https://pypi.org/project/curl-cffi/) で HTTP セッションを管理します。
- [jq](https://pypi.org/project/jq/) で jq 式を使って JSON を解析します。

## 使い方

ID は先頭のゼロを保持するため、文字列で渡します。レース情報と競走馬のプロフィールは、それぞれ要素が1件のリストで返ります。各行は通常の辞書です。以下では、2012年の有馬記念とゴールドシップを例に説明します。

### 出馬表の取得

```python
import keibascraper as ks

races, entries = ks.load("entry", "201206050810")
print(races[0]["id"], races[0]["race_date"])  # 201206050810 2012-12-23
for runner in entries:
    print(runner["horse_number"], runner["horse_name"], runner["weight"])
```

馬体重（`weight`）と増減（`weight_diff`）は、値がない項目ごとに `None` になります。馬体重が欠けているだけでは、未発表、出走取消、取得元のデータ欠損のいずれかを判別できません。

### レース結果の取得

```python
import keibascraper as ks

races, results = ks.load("result", "201206050810")
winner = next(row for row in results if row["rank"] == 1)
print(races[0]["id"], winner["horse_name"])  # 201206050810 ゴールドシップ
print(ks.normalize_race_name(races[0]["race_name"]))  # 有馬記念
```

### オッズの取得

```python
import keibascraper as ks

odds = ks.load("odds", "201206050810")
runner = next(row for row in odds if row["horse_number"] == 13)
print(runner["win"], runner["show_min"], runner["show_max"])  # 2.7 1.3 1.5
```

### 血統と競走履歴の取得

```python
import keibascraper as ks

horses, history = ks.load("horse", "2009102739")
print(horses[0]["id"], horses[0]["father_name"])  # 2009102739 ステイゴールド
print(history[0]["race_date"])  # 2015-12-27
```

### データの読み方（3.2.2）

- `ks.load()` と `Client.load()` は、どちらも辞書のキーに型情報を付けているため、対応するエディタで入力補完が効きます。戻り値の型は `(list[Race], list[Entry])`、`(list[Race], list[Result])`、`list[Odds]`、`(list[Horse], list[History])` のいずれかです。詳細は[カラム一覧](https://github.com/new-village/KeibaScraper/blob/v3.2.2/Schema.md)をご覧ください。
- レース情報の `races[0]["id"]` と出走馬の `race_id`、競走馬情報の `horses[0]["id"]` と各行の `horse_id` をそれぞれ結合キーに使います。日付は `YYYY-MM-DD` 形式です。走破タイム（`rap_time`）や1着馬とのタイム差（`diff_time`）の単位は秒です。
- `race_name` には取得元の表記が残ります。表示用に `normalize_race_name()` を使うと、先頭の回次と末尾のグレードを除き、たとえば `第57回有馬記念(GI)` を `有馬記念` にできます。同じ名前のレースが複数あるため、データの結合には ID を使ってください。
- 賞金の単位は万円です。`max_prize` は、出馬表では予定の1着本賞金、結果では1着馬の獲得賞金です。レース前の予測に使う特徴量を作る際は、両者を区別してください。出走馬ごとの賞金が欠けている場合は、従来どおり `0.0` になります。
- 3.2.2 から、競走履歴のコース種別をレース情報と同じ表記（`芝`、`ダート`、`障害`）に統一しました。これに伴い、`東京ダ1600` のような略記は `東京ダート1600` になります。すでに保存したデータは変わりません。
- 出走馬ごとの `id` は、レースIDと2桁の馬番を連結した値です。どちらかが欠けると `None` になることがあります。オッズが欠けている場合や、タイム差の計算に必要な2頭分の走破タイムがそろわない場合も、該当する値は `None` になります。

### 複数レースの一括取得

`race_list(year, month)` は、各開催日の1〜12Rに対応するレースIDの候補を生成します。結果が公開されていない候補も含まれます。メモリ使用量を抑えるには、1レースずつ処理してください。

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

### クライアントの再利用（3.2.1）

連続してデータを取得する場合は `Client` を使えます。戻り値は `load()`、`race_list()` と同じです。トップレベルの関数は従来どおりの通信設定で、その都度最新のデータを取得します。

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

`Client` は同期処理用です。スレッドごとに1つ作成してください。必要なときにセッションを開き、netkeiba と Yahoo の接続を別々に管理します。`with` ブロックを抜けると、セッションとキャッシュへの接続を閉じます。`with` を使わずに作成した場合は、使い終わったら `client.close()` を呼んでください。

#### レスポンスのキャッシュ

ディスクへのキャッシュは既定で無効です。`cache_dir` を指定すると、解析に成功したレスポンスの本文を、そのディレクトリ内の `keibascraper.sqlite3` に保存します。キャッシュが見つかると、現在の解析ルールで本文を読み直します。通信は発生せず、リクエスト間隔に応じた待機もありません。

| `cache_ttl` のキー | ページ | 有効化した場合の既定の保存期間 |
| --- | --- | --- |
| `entry` | 出馬表 | 10分 |
| `result` | レース結果 | 30日 |
| `horse` | 血統 | 30日 |
| `history` | 競走履歴 | 24時間 |
| `cal` | 月間開催カレンダー | 24時間 |
| `odds` | オッズ | 無効 |

ページごとの保存期間は秒単位で指定します。`0` を指定した種類はキャッシュの読み書きを行いません。更新される可能性がある直近のレース結果には、短い保存期間を設定するか、強制再取得を使ってください。競走馬情報の取得時は、血統と競走履歴を別々に管理します。

`load` と `race_list` は、いずれも `force_refresh=True` を指定するとキャッシュを読まずに再取得します。取得と解析の両方に成功した場合にのみ、保存済みのページを更新します。エラーは呼び出し元に伝わります。期限切れのページは返さず、次に取得に成功した時点で置き換えます。

```python
with ks.Client(cache_dir="./keiba-cache") as client:
    client.clear_cache("result", "202006030711")  # one race
    client.clear_cache("cal", "2020-04")           # one month (YYYY-MM)
    client.clear_cache("horse", "1994108729")     # pedigree and history
    client.clear_cache("entry")                    # all race cards
    # client.clear_cache()                         # all cached responses
```

`clear_cache` は削除したページ数を返します。同じディレクトリのほかのファイルには影響しません。キャッシュの保存先でエラーが発生すると `ks.CacheError` が送出されます。

#### 通信設定

- `interval` は、同じクライアントから送信するリクエストの開始時刻の間隔です。再試行も含め、既定は2.5秒です。初回はすぐに送信します。
- `timeout` は1回の試行ごとのタイムアウトで、既定は20秒です。
- `retries` は初回の失敗後に再試行する回数で、既定は2回です。`0` で無効にできます。タイムアウト、一時的な接続エラー、HTTP 408、429、500、502、503、504 が対象です。待機時間は1秒から始まり、32秒を上限に倍増します。`Retry-After` や指定した通信間隔のほうが長い場合は、その時間を優先します。HTTP 403、証明書エラー、解析失敗などは再試行しません。再試行しても取得できない場合は、元の例外を原因として保持した `ks.FetchError` が送出されます。

### SQLite のテーブルとインデックス

`create_table_sql()` と `create_index_sql()` は SQL 文字列を返します。たとえば、出馬表の先頭2列は `race_id TEXT` と `bracket INTEGER` です。

```python
import sqlite3
import keibascraper as ks

connection = sqlite3.connect(":memory:")
for table in ("entry", "result", "history"):
    connection.execute(ks.create_table_sql(table))
    connection.executescript(ks.create_index_sql(table))
connection.close()
```

3.1.7 以降、インデックス名には `idx_result_race_id` のようにテーブル名が含まれます。パッケージをアップグレードしても既存のデータベースは変わりません。旧版を使っていた場合は、新しいインデックスを追加する前に、`race_id` や `horse_id` という名前で同じ列のインデックスがすでに作成されていないか確認してください。

## API リファレンス

### `load` 関数

```python
keibascraper.load(data_type, entity_id)
```

netkeiba.com から、指定したデータ種別と ID に対応するデータを取得します。

**引数**

- `data_type`（str）で取得するデータの種類を指定します。`'entry'`、`'result'`、`'odds'`、`'horse'` に対応しています。
- `entity_id`（str）にはレースIDや馬IDを指定します。

**戻り値**

- `'entry'` と `'result'` では、レース情報のリスト `[{race}]` と、各出走馬の情報または結果のリスト `[{entry1}, {entry2}...]` が返ります。
- `'odds'` では、オッズのリスト `[{odds1}, {odds2}...]` が返ります。
- `'horse'` では、血統情報のリスト `[{horse}]` と競走履歴のリスト `[{result1}, {result2}...]` が返ります。

**例外**

- 未対応のデータ種別を指定すると `ValueError` が送出されます。
- データの取得または解析に失敗すると `RuntimeError` が送出されます。

### `race_list` 関数

```python
keibascraper.race_list(year, month)
```

指定した年月のレースID一覧を取得します。

**引数**

- `year`（int）に対象の年を指定します。
- `month`（int）に対象の月を指定します。

**戻り値**

レースIDのリスト（list）が返ります。

## 設定とエラー処理（3.2.0）

`keibascraper/config/` 内の各 JSON ファイルは、1種類のレスポンスまたはテーブルを定義します。ローダーは初回の使用時に定義を検証し、キャッシュします。編集した定義をネットワークに接続せずに検証するには、リポジトリのルートで以下のコードを実行します。

```python
import json
from pathlib import Path
import keibascraper as ks

path = Path("keibascraper/config/race.json")
ks.validate_config(json.loads(path.read_text(encoding="utf-8")), path.stem)
```

セレクタの構文、正規表現、関数名と引数、列の参照先、制約を検証します。検証に失敗すると `ConfigError` が送出されます。この操作で新しい定義がインストールされたり、実際のページにアクセスしたりすることはありません。

HTML の取得元が1つの場合は `selector` を使います。必要に応じて `attribute` に `href`、`title`、`text`（既定値）などを指定できます。複数の取得元を優先順に指定する場合は `sources` を使います。次の天候の例では、アイコンのラベル、タイトル、旧形式の本文の順に値を探します。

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

パーサーは、空でない値のうち抽出と変換に最初に成功したものを使います。従来の単一セレクタと登録済みの `pre_func` も引き続き使えます。ほかの列から値を計算する場合、`post_func` から現在の列とそれより前の列を参照できます。

| 列の設定項目 | 動作 |
| --- | --- |
| `description` | 返されるレコードを変更せずに、列の説明を記載できます。 |
| `default` | 変換後の欠損値を指定した値で置き換えます。ゼロはそのまま保持します。 |
| `nullable` | 既定は `true` です。`false` にすると欠損値を許可せず、SQL に `NOT NULL` を追加します。 |
| `allowed_values` | 変換と既定値の適用後に、null 以外の値を指定した候補に制限します。 |
| `primary_key` | SQLite の主キーを指定します。`id` 列では既定で `true` です。 |
| `db_index` | `create_index_sql()` でその列のインデックスを生成します。 |

既存のデータベースは変更されません。3.2.0 からは馬場状態が `稍重` の場合にそのままの表記を保持し、コース情報が不完全な場合は `None` を返します。

### 例外処理

スクレイパー固有の例外はすべて `KeibaScraperError` と `RuntimeError` を継承します。個別の例外を先に捕捉してください。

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

`DataNotFoundError` と `ValidationError` は `ParseError` のサブクラスです。`load()` に未対応のデータ種別を渡すと、従来どおり `ValueError` が送出されます。`create_table_sql()` をデータ種別の指定なしで呼び出した場合は、Python プロセスを終了せずに `ValueError` を送出します。

### テスト

`python -m unittest` でオフラインテストを実行します。すべてのローダー向けに用意した小さな HTML・JSON のサンプルと、メモリ上の SQLite を使うテストが含まれます。通常の CI ジョブでもこれらを実行します。

Python 3.13 では、さらに mypy による API の型チェックを行い、実行文と分岐を合わせたカバレッジが90%以上であることを確認します。行ごとの結果は、成果物 `offline-coverage` をダウンロードして確認できます。ネットワーク接続が必要なテストも含める場合は、リポジトリのルートで `KEIBASCRAPER_LIVE_TESTS=1 python -m unittest` を実行してください。

## 開発への参加

不具合の報告や改善の提案を歓迎します。[GitHub リポジトリ](https://github.com/new-village/keibascraper)で Issue を作成するか、プルリクエストを送ってください。

開発に参加する際は、次のガイドラインに沿ってください。

- **コーディング規約**　PEP 8 に従ってください。
- **テスト**　変更後も既存のテストが通ることを確認し、新機能にはテストを追加してください。
- **ドキュメント**　必要に応じてドキュメントと docstring を更新してください。

## ライセンス

このプロジェクトは Apache License 2.0 のもとで公開されています。詳細は [LICENSE](https://github.com/new-village/keibascraper/blob/main/LICENSE) をご覧ください。

**免責事項**　本ライブラリは個人利用および教育目的を想定しています。ウェブサイトのスクレイピングは、利用規約や適用法令に違反する場合があります。netkeiba.com の利用規約を確認し、遵守してください。
