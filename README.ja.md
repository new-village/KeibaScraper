# KeibaScraper 日本語ガイド

レースID・馬IDを指定してデータを取得する Python ライブラリです。月単位でレースIDを集め、1レースずつ処理できます。保存先や予測の実行時刻は利用側で決められます。

```sh
python -m pip install --upgrade keibascraper
```

## まず1レース取得する

```python
import keibascraper as ks

race_id = "201206050810"
races, results = ks.load("result", race_id)
race = races[0]
print(race["id"], race["race_date"], ks.normalize_race_name(race["race_name"]))
# 201206050810 2012-12-23 有馬記念

for row in results:
    print(row["rank"], row["horse_name"], row["rap_time"])
```

ID は文字列で渡します。レース情報と血統情報も1件の辞書を含むリストで返ります。

| 呼び出し | 戻り値 | 結合に使うキー |
| --- | --- | --- |
| `ks.load("entry", race_id)` | レース情報、出馬表 | レースの `id` と出走馬の `race_id` |
| `ks.load("result", race_id)` | レース情報、着順ごとの結果 | レースの `id` と結果の `race_id` |
| `ks.load("odds", race_id)` | 単勝・複勝オッズのリスト | `race_id` と `horse_number` |
| `ks.load("horse", horse_id)` | 血統、競走履歴 | 血統の `id` と履歴の `horse_id` |

出馬表・結果・オッズ・履歴の `id` はレースIDと2桁の馬番を連結した値です。作成に必要な情報が欠けると `None` になります。[カラム一覧](Schema.md)も参照してください。

## 過去の結果を月ごとに取得する

```python
import keibascraper as ks

with ks.Client() as client:
    for race_id in client.race_list(2025, 1):
        try:
            races, results = client.load("result", race_id)
        except ks.DataNotFoundError:
            print("結果なし", race_id)
            continue
        print(race_id, len(results))  # ここで1レース分ずつ保存
```

`race_list(year, month)` は開催情報から各日1〜12Rの候補を作ります。未開催や結果未掲載のIDも含まれることがあります。通信に失敗した場合は `FetchError` が発生します。大量に取得する場合はアクセス間隔を確保してください。

## 前日の出馬表と当日の更新

```python
import keibascraper as ks

race_id = "201206050810"
races, entries = ks.load("entry", race_id)
for entry in entries:
    print(entry["horse_id"], entry["weight"], entry["weight_diff"])

odds = ks.load("odds", race_id)
by_number = {row["horse_number"]: row for row in odds}
print(by_number[13]["win"])
```

- `ks.load()` と `ks.Client()` の既定では、毎回ネットワークから取得します。オッズは取得した時点ごとに別途時刻を付けて保存してください。過去レースのオッズは、発走前の特定時点の値とは限りません。
- 馬体重と増減はそれぞれ独立して欠損し得ます。馬体重が `None` という情報だけでは未発表・取消・取得元の欠損を区別できません。
- `Client(cache_dir=...)` を使う場合、出馬表の既定の保存期限は10分です。当日の更新には `client.load("entry", race_id, force_refresh=True)` を使えます。オッズは既定で保存されません。

## 3.2.2 のデータ定義

- `race_name` は取得元の表記を残します。表示用の `ks.normalize_race_name()` は「第57回有馬記念(GI)」を「有馬記念」にします。レースの識別にはIDを使います。
- `max_prize` の単位は万円です。出馬表では予定の1着本賞金、結果では1着馬の獲得賞金を表します。予測時には結果の値を出馬表の代用にしないでください。出走馬ごとの `prize` の欠損は従来どおりゼロになります。
- 競走履歴でも `type` は「芝」「ダート」「障害」です。旧版で「東京ダ1600」だった `course` は「東京ダート1600」になります。保存済みのデータは変更しません。
- 取得結果は通常の辞書です。型に対応したエディタでは `ks.load()` と `client.load()` の両方でキーを補完できます。予測用の履歴は、予測時点より前に確定したものに絞ってください。
