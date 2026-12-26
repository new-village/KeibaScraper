# KeibaScraper 4

[![CI](https://github.com/new-village/KeibaScraper/actions/workflows/ci.yaml/badge.svg?branch=main)](https://github.com/new-village/KeibaScraper/actions/workflows/ci.yaml)
[![PyPI](https://img.shields.io/pypi/v/keibascraper)](https://pypi.org/project/keibascraper/)

[English](./README.md) · [項目一覧](./Schema.md) · [設計方針](./docs/architecture.ja.md) · [開発・リリース手順](./CONTRIBUTING.md)

[JRA公式サイト](https://jra.jp/)からレースと競走馬の情報を取得し、型定義付きのPython辞書を返します。v4はPython 3.10以上に対応し、取得元をJRAに限定しています。v3とは互換性がありません。v3の12桁のレースIDは使えないため、開催日を含む16桁のIDを取得し直してください。出走履歴は `load("horse", horse_id)` で血統と一緒に返します。netkeibaからの取得とSQL生成は廃止しました。

## インストール

```bash
python -m pip install --upgrade "keibascraper>=4,<5"
```

## 開催日を指定して結果を取得する

レースIDは開催日（YYYYMMDD）、競馬場コード、開催回、開催日次、レース番号（各2桁）をつないだ16桁の文字列です。`race_list` を事前に呼ばずに直接指定できます。日付指定ではその日に全場で公開されているレースIDだけを返します。開催なし、出馬表未掲載の場合は `[]` です。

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

月指定・日付指定ともに、JRAのレース選択画面に掲載されたレース番号を使います。月指定では競馬場・開催日ごとに1回ずつ追加で通信します。取りやめで一覧から外れたレースは除き、後続のレース番号はそのまま返します。延期で開催日が変わったら、新しい日付でIDを取得し直してください。結果を直接指定し、JRAが該当する情報がないと明示した場合は `DataNotFoundError` になります。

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

## 週末の出馬表と更新

GⅠの出馬表の `pre_rating` はレース前の最高評価です。結果・出走履歴の `rating` はそのレースでの評価です。どちらも未掲載の場合は `None` になります。

`entry` と `result` は共に `(Race, list[Runner])` を返します。すべてのキーがあり、馬体重など未発表の値は `None` です。最新情報は同じIDで `load("entry", race_id)` を再実行してください。過去の出馬表は掲載が終了する場合があります。表示順や人気は変わるため、欠損のないレースIDと馬IDを使って照合してください。

以下の項目は同じページから取得でき、追加の通信は発生しません。

| 項目 | 値 |
|---|---|
| `Runner.blinkers` | 今回の出走にブリンカー着用の印があれば `True`、印がなければ `False`、表示欄自体がなければ `None` です。 |
| `Runner.training_center` | 出馬表の調教師名に併記された所属（`美浦`、`栗東` など）です。レース結果など、所属の記載がない場合は `None` です。 |
| `Race.incidents` | レース結果の「競走中の出来事等」の原文を、掲載順に1件ずつ文字列のリストで返します。出馬表や記載がない結果では `None` です。 |

`load("horse", horse_id)` の出走履歴では、3項目とも `None` です。後から調教師の所属を参照したい場合は出馬表を保存してください。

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

## 血統と出走履歴

**Runnerから削除した項目** — `owner`（馬主）と `breeder`（生産者）は `Horse` のプロフィールから取得してください。現在の馬主は出走時と異なる場合があります。出走履歴の `opponent_name`（相手馬名）は廃止しました。JRAの結果を取得できる場合は `load("result", race_id)` で他の出走馬を確認できます。

出走馬の `horse_id` が取得できた場合に、その10桁のIDを指定します。デビュー前の馬でJRAが出走履歴なしと表示している場合も、`load("horse", horse_id)` で血統を含むプロフィールを取得でき、履歴は空リスト（`[]`）になります。各走の組を維持してください。JRAの履歴表では結果画面より掲載項目が少ない場合があります。現在のプロフィールで過去走の欠損を補うことはありません。

地方・海外のレースなど、JRAの結果リンクがない履歴では、`Race` と `Runner` に同じ**疑似レースID**が入ります。例えば2026年5月22日の園田「3歳C1二」は `20260522XLW5Q23W` です。9文字目の `X` で判別できます。開催日も欠けている場合は両方とも `None` です。`entry`・`result`・`odds`・`votes` に指定できるのは数字16桁のJRAレースIDだけです。

開催日・競馬場・レース名・コース種別・距離の5項目が同じなら、馬が違っても同じIDになります。JRAがレース名を省略した場合など、別のレースで5項目が一致することもあるため、データを結合する際は注意してください。詳しくは[IDの生成規則](./Schema.md#synthetic-race-ids)をご覧ください。

```python
import keibascraper as ks

horse, history = ks.load("horse", "2022105102")
print(horse["horse_name"], horse["sire_name"], horse["dam_name"])
for race, row in history:
    print(race["race_id"], race["race_date"], race["place"], row["rank"])
```

## 全8券種のオッズ

1回の呼び出しで7画面の取得を並行して開始します。単勝と複勝は同じ画面です。券種のキーは単勝 `win`、複勝 `place`、枠連 `bracket`、馬連 `quinella`、ワイド `wide`、馬単 `exacta`、三連複 `trio`、三連単 `trifecta` です。発売対象外の券種は空リストです。1画面でも取得に失敗すると呼び出し全体が失敗します。

`odds["race_id"]` は全行共通のレースIDで、発売前でも取得できます。8券種だけを順に処理する場合は `typing.get_args(ks.BetType)` を使います。各行の買い目は払戻と共通のタプル `numbers` です。複勝・ワイドは `odds_min` と `odds_max`、他の券種は `odds` を使います。

### オッズを時系列で並べる

`source_time` は日本時間の `datetime.time`（タイムゾーン情報なし）です。同じレース・券種・買い目のオッズをこの値で並べられます。

| 状態 | 各行の `Odds` | 全体の `OddsData` |
|---|---|---|
| 発売前 | 行なし | `None` |
| 前日以前のオッズ | `00:00` | `00:00` |
| 当日の途中オッズ | JRA更新時刻 | 各行の時刻の最頻値 |
| 最終・確定オッズ | 発走時刻 | 発走時刻 |

途中オッズの更新日がレースIDの先頭8桁の開催日と異なる場合や、「前日」と表示された場合は `00:00` にします。時刻しか表示されない場合は、キャッシュから読み込むときも元の取得日（日本時間）で判定します。

全体の時刻は全券種の買い目を1行ずつ数えて決めます。`00:00` を含め、`None` は除きます。同数の場合は上記の券種順で先に出た時刻を返します。どの画面にも発走時刻がない場合、最終オッズの各行は `None` です。時刻のある行がなければ全体も `None` です。

### オッズの取得日時を記録する

前日オッズなど、複数回取得しても `source_time` が同じになる場合があります。最終オッズの発走時刻からも、JRAが公表した時刻はわかりません。全8券種の取得が完了した直後に、取得1回につき1つの `collected_at` をタイムゾーン付きで記録します。下の例では、オッズのキャッシュが有効な場合も最新のデータを取得するように `force_refresh=True` を指定しています。

この例では最終オッズと払戻金も照合します。発走前に使う場合は、`result` の取得と払戻金のループを省いてください。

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

## 確定後の発売票数

`ks.load("votes", race_id)` で[JRAの発売票数PDF](https://www.jra.go.jp/datafile/seiseki/report/)を取得します。解析に使う `pypdf` は自動でインストールされます。JRAは開催翌日にPDFを掲載し、通常60日間公開します。過去の分析に使える確定値で、`source_time` はありません。レース前には取得できません。

`VotesData` は `race_id` と、`OddsData` と同じ8券種のリストを持ちます。少頭数のレースの枠連など、発売されない券種は `[]` です。各買い目の [Vote](./Schema.md#vote) は `race_id`・券種・`numbers` でオッズや払戻金と結合できます。

- `votes` は100円単位の票数、`amount_yen` はその100倍の金額です。括弧付きの票数は返還分（`refunded=True`）です。横線の行は票数・金額ともに `None` で、`refunded=False` です。
- `total_votes` は返還分を除いた券種別の総票数で、各行に同じ値が入ります。`vote_share` はその総票数に占める買い目の割合（0〜1）です。返還・横線の行は `None`、0票の行は `0.0` です。
- `popularity` は返還を除く1票以上の買い目を票数順に並べた人気順位です。同票は同順位（1、2、2、4位）で、対象外の行は `None` です。`is_winner` は同着を含むすべての的中買い目で `True` になります。

次の例は、前週の日曜日に勝った馬の単勝票数を表示します。同じ `Client` は直近の1場・1日分の解析結果を再利用するため、レースID順に取得すると効率的です。PDFが未掲載・掲載終了の場合は `DataNotFoundError`、買い目の欠落や合計票数の不一致がある場合は `ParseError` になります。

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

## 即PAT（任意）

**`purchase()` は実際の購入を確定します。成立後の取消・変更はできません。** 以下の例は関数と買い目を定義するだけです。`submit_order` を呼ぶと、追加の対話なしで送信まで進みます。

JRAのPC版通常投票と登録銀行からの入金指示を対象にしています。20歳以上の加入者本人による利用に限ります。[即PAT約定](https://www.jra.go.jp/dento/soku/pdf/yakujo_soku.pdf)と[禁止・注意事項](https://www.jra.go.jp/dento/soku/instructions/kinshi.html)を確認してください。代理投票、商業目的の利用、取得情報の第三者への提供は禁止されています。JRAは連携アプリでの投票を保証していません。[操作ガイド](https://www.jra.go.jp/dento/soku/instructions/guide.html)と[公式体験版](https://jra.jp/IPAT_TAIKEN/index.html)に基づいて検証しました。体験版では入金できないため、入金にはガイド28ページに基づく模擬画面を使用しています。

開発中の動作確認では、macOSで本番PC版への手動ログイン（Chrome）と自動ログイン（`PatClient` と新規Chromiumセッション）に各1回成功しました。自動ログインでは番号の保存をオフにし、通常投票ボタンと購入限度額の表示を確認しました。Linuxのクラウド環境では加入者情報の再入力を求められ、原因は未特定です。本番での入金・投票は行っていません。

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

`credentials` は呼び出し側で用意し、次の4項目をすべて半角の文字列で渡します。先頭のゼロも保持してください。

| キー | 内容 |
|---|---|
| `subscriber_id` | 即PATの加入者番号（数字8桁、5または6で始まり、55始まりを除く） |
| `pin` | 暗証番号（数字4桁） |
| `pars_number` | P-ARS番号（数字4桁） |
| `inet_id` | INET-ID（英数字8文字、I・Oを除く） |

`with` に入ると専用のChromiumでログインし、終了時はログアウトを試みてセッションを破棄します。同じスレッドで1回だけ使ってください。認証情報とCookieを保存せず、公開情報の `Client` とも共有しません。ブラウザーのデバッグ出力は無効にしてください。認証情報の保管、購入判断、資金管理、履歴の保存は呼び出し側が担当します。入金指示に必要な暗証番号だけはセッション中にメモリに保持し、終了時に参照を破棄します。

[JRAの動作確認環境](https://www.jra.go.jp/dento/dousa.html)に記載の推奨解像度を満たすように、画面を1280×900に設定し、JavaScriptを有効にしています。ブラウザーがCookie無効と報告した場合は、認証情報を入力する前に停止します。ログイン情報の保存欄はオフのままです。Linux上のChromiumはJRAの動作確認対象に含まれていません。

ログイン時の `PatError` は、入力欄の照合失敗、送信操作を確認できない場合、操作後の画面遷移がない場合、遷移後にメニューを確認できない場合を区別します。再入力の要求（`re-entry`）はブラウザーの警告（`browser alert`）とページ内の表示（`page text`）を区別し、どの段階で検出したかを示します。

- `re-entry of member details` は、加入者番号・暗証番号・P-ARS番号の3項目をまとめて挙げる再入力要求です。原因や該当項目は特定できません。送信を繰り返さず、本人が手元で設定先と入力内容を照合してください。特に `pin` と `pars_number` はどちらも数字4桁のため、取り違えても形式検査を通ります。
- `after a background POST response` は、加入者情報の画面で非同期のPOSTに応答があったことだけを示します。HTTP 200でも再入力を求められる場合があります。
- [暗証番号を複数回間違えた旨の表示](https://www.jra.go.jp/faq/pop04/1_4.html)が出た場合は、利用が一時停止されている可能性があります。JRAの案内に従ってください。

ログイン中のブラウザーダイアログ、約定への同意や本人の確認が必要な表示では、自動で同意・再送せずに停止します。投票メニューでは通常投票ボタンと購入限度額の両方を確認します。診断にはエラーの定型文だけを使い、警告の原文、認証情報、Cookie、送信内容は共有しないでください。

- `balance()` は画面上の購入限度額を円単位の整数で返します。
- `history()` は当日分の受付一覧（照会内容・受付番号・受付時刻）を返します。買い目の詳細は公式画面で確認してください。公式体験版の再生では模擬投票の前後で一覧が変わらず、新しい受付番号の反映は検証できませんでした。
- `purchase(race_id, bets)` は日本時間の当日か翌日のJRAの1レースを対象に、1〜255点を受け取ります。全8券種でオッズと同じ `bet_type` と `numbers` を使います。枠連は枠番、馬単・3連単は着順どおりで、それ以外は昇順に正規化します。重複は不可です。1点100〜999,900円の100円単位、1回の合計は100万円までです。
- 任意のキーワード引数 `confirm_before` にタイムゾーン付き日時を渡すと、購入準備前と確定前に期限を検査し、確定ボタンの待ち時間を制限します。JRAへの到着時刻は保証できません。成否不明の場合は再送しないでください。
- 公開出馬表で16桁のIDを照合し、PAT画面で競馬場・曜日・レース番号、券種、買い目、個別金額、合計を確認します。不正な引数は `ValueError`、ログイン失敗や確定前の照合不一致は `PatError` になります。照合できなければ確定しません。

`PatPurchase` には依頼内容と合計が入ります。`accepted` は受付明細と受付番号を確認済み、`rejected` は全件不受理の明示、`unknown` は成否不明です。後者2つでは `receipt_number` は `None` です。認証・購入確定を自動再試行しません。入力途中の失敗や受付未確認の後は同じセッションでの追加購入を止めます。**`unknown` でも購入が成立している可能性があります。再送せず、[JRAの案内](https://www.jra.go.jp/faq/pop04/1_5.html)に従って公式の投票履歴を確認してください。** 別セッションとの重複は検出できません。

### 登録銀行からの入金

**`pat.deposit(1000)` を呼び出すと、登録銀行から即PATへ実際に1,000円の入金を指示します。** ログインや購入の際に自動で入金することはありません。ペイジー入金と出金には対応していません。

- `amount_yen` は100円単位の正の整数です。ライブラリの上限は1セッション合計5,000円です。別セッションの金額は合算しません。
- [JRAの手数料案内](https://www.jra.go.jp/faq/pop04/1_37.html)に従い、画面で1回目または2回目と確認できる場合だけ進みます。夜間発売中は翌日分に数えます。回数・金額などを確認できない場合は実行前に `PatError` で止まります。
- `PatDeposit` の `accepted` は入金指示の受付を示し、銀行処理中の場合もあります。購入限度額への反映は公式画面で確認してください。`unknown` では再送せず「入出金履歴照会」を確認してください。確認途中の失敗や成否不明の後は、同じセッションで入金と購入を停止します。

## 通信と例外

### 通信間隔と再試行

複数のレースを取得するときは、スレッドごとに1つの `Client` を使い回してください。JRAの利用条件を守り、アクセス頻度を抑えてください。既定では通信開始の間隔を2.5秒以上空けます（`interval=2.5`）。オッズの7画面は同時に取得を開始し、まとめて1回と数えます。同じクライアントを使うループでは、追加の `sleep` は不要です。`ks.load` や `ks.race_list` は呼び出すたびに新しいクライアントを作るため、呼び出し間で通信間隔を共有しません。

タイムアウトの既定値は20秒（`timeout=20`）です。タイムアウト、SSLエラーを除く接続エラー、HTTP 408・429・500・502・503・504 では、既定で最大2回再試行します（`retries=2`）。指数バックオフによる待ち時間は1秒から始まり、最大32秒まで倍増します。`Retry-After` や通信間隔の設定でさらに長い待ち時間が必要な場合は、そちらを優先します。

### キャッシュの再利用

ディスクキャッシュは既定で無効です。`cache_dir` を指定すると、次回の実行時にもデータを再利用できます。下の例では、2回目の呼び出しで保存済みの結果ページを再解析するため、JRAへの通信は発生しません。

```python
import keibascraper as ks

race_id = "2025060105021211"
with ks.Client(cache_dir=".cache") as client:
    race, runners = client.load("result", race_id)
    cached_race, cached_runners = client.load("result", race_id)
```

解析に成功したHTMLまたはPDFと保存日時を、データ種別とIDごとにSQLiteに記録します。読み出すたびに現在のパーサーで再解析します。更新時は前の内容を上書きし、解析に失敗したページは保存しません。

- レース結果・競走馬のページと発売票数PDFは30日間、終了した日・月のレースID一覧は1日間再利用できます。
- `client.clear_cache("votes", race_id)` で、そのレースを含む1場・1日分の発売票数をまとめて削除できます。`cache_ttl={"votes": 0}` で発売票数のメモリ・ディスク両方の再利用を無効にできます。
- 出馬表は常に取り直します。オッズを60秒間保存するには、`cache_dir` と併せて `cache_ttl={"odds": 60}` を指定します。
- クライアントのメソッドに `force_refresh=True` を指定すると再取得します。`client.clear_cache()` でキャッシュをすべて削除できます。

### 例外

- `ValueError` は入力値が不正な場合です。
- `DataNotFoundError` は未掲載などの場合に `data_type` と `entity_id` を含みます。
- `FetchError`、`ParseError`、`CacheError` はそれぞれ通信、画面解析、保存の失敗を表します。ライブラリ独自の例外は `KeibaScraperError` を継承します。

## 開発時のオフライン検証

以下はリポジトリのルートでPython 3.13を使って実行します。CIではPython 3.13、3.14、3.15でテストし、Python 3.13で分岐カバレッジと厳格な型チェックを実行します。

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

## ライセンス

[Apache-2.0](./LICENSE)
