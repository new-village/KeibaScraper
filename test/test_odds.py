import itertools
import json
import tempfile
import threading
import unittest
from datetime import date, datetime, time
from typing import get_args
from unittest.mock import patch

import keibascraper as ks
from keibascraper.jra import JST
from keibascraper.odds import parse_odds

RID = "2025060105021211"
HEAD = """<title>オッズ</title><div class="race_header">
<div class="date_line"><div class="date">2025年6月1日（日曜） 2回東京12日</div>
<div class="cell time">発走時刻：<strong>15時40分</strong></div></div>
<div class="race_number"><img alt="11レース"></div></div>
<div class="refresh_line"><div class="time">13時41分現在オッズ</div></div>
<div id="odds_list">"""


def snapshot():
    # A compact three-runner matrix, including two horses in one frame.
    nums = range(1, 4)
    rows = ""
    for n in nums:
        frame = {
            1: '<td class="waku"><img alt="枠1白"></td>',
            2: '<td class="waku" rowspan="2"><img alt="枠2黒"></td>',
            3: "",
        }[n]
        rows += f"""<tr>{frame}<td class="num">{n}</td><td class="odds_tan">3.0</td>
        <td class="odds_fuku"><span>1.5</span>-<span>1.9</span></td></tr>"""
    pages = {"1": HEAD + f'<table class="tanpuku"><tbody>{rows}</tbody></table></div>'}
    for code, css in zip("345678", ("waku", "umaren", "wide", "umatan", "fuku3", "tan3")):
        data = HEAD.replace("13時41分", "13時42分")
        groups = {
            "3": [(1, 2), (2, 2)],
            "4": itertools.combinations(nums, 2),
            "5": itertools.combinations(nums, 2),
            "6": itertools.permutations(nums, 2),
            "7": [(1, 2, 3)],
            "8": itertools.permutations(nums, 3),
        }
        for *prefix, end in groups[code]:
            cap = "-".join(map(str, prefix))
            if code == "3":
                cap = f'<img alt="枠{cap}白">'
            data += "<li>"
            if code == "8":
                data += "".join(
                    f'<div class="p_line"><span class="num">{n}</span></div>' for n in prefix
                )
            value = "48.2-54.2" if code == "5" else "2,000.4"
            data += f'''<table class="{css}"><caption>{cap}</caption><tbody>
            <tr><th>{end}</th><td>{value}</td></tr><tr><th>1</th><td> </td></tr>
            </tbody></table></li>'''
        pages[code] = data + "</div>"
    return pages


class OddsTest(unittest.TestCase):
    def setUp(self):
        today = patch("keibascraper.jra.today", return_value=date(2025, 6, 1))
        self.today = today.start()
        self.addCleanup(today.stop)

    def test_other_day_uses_midnight_for_all_markets(self):
        pages = snapshot()
        with patch.object(ks.Client, "_request", side_effect=lambda screen, token, lane: pages[lane]):
            for day in (date(2025, 5, 31), date(2025, 6, 2)):
                self.today.return_value = day
                data = ks.load("odds", RID)
                self.assertEqual(data["source_time"], time(0, 0))
                for kind in get_args(ks.BetType):
                    self.assertTrue(all(row["source_time"] == time(0, 0) for row in data[kind]))

    def test_explicit_odds_dates_override_fetch_date(self):
        pages = snapshot()
        for line in (
            "前日18時00分現在オッズ",
            "前日最終オッズ",
            "5月31日（土曜）18時00分現在オッズ",
            "2024年6月1日18時00分現在オッズ",
        ):
            with self.subTest(line=line):
                pages["1"] = snapshot()["1"].replace("13時41分現在オッズ", line)
                data = parse_odds(pages, RID)
                self.assertEqual(data["win"][0]["source_time"], time(0, 0))
                self.assertEqual(data["source_time"], time(13, 42))
        self.today.return_value = date(2025, 6, 2)
        pages["1"] = snapshot()["1"].replace("13時41分", "2025年6月1日13時41分")
        data = parse_odds(pages, RID)
        self.assertEqual(data["win"][0]["source_time"], time(13, 41))
        self.assertEqual(data["source_time"], time(0, 0))

    def test_historical_final_and_advance_times(self):
        self.today.return_value = date(2026, 1, 1)
        pages = {
            code: html.replace("13時41分現在", "最終").replace("13時42分現在", "最終")
            for code, html in snapshot().items()
        }
        data = parse_odds(pages, RID)
        self.assertEqual(data["win"][0]["source_time"], time(15, 40))
        self.assertEqual(data["source_time"], time(15, 40))
        self.today.return_value = date(2025, 5, 31)
        advance = parse_odds(pages, RID)
        self.assertEqual(advance["source_time"], time(0, 0))
        self.assertEqual(advance["trifecta"][0]["source_time"], time(0, 0))

    def test_cached_odds_keep_original_jst_date(self):
        pages = snapshot()
        with (
            tempfile.TemporaryDirectory() as d,
            ks.Client(cache_dir=d, cache_ttl={"odds": 60}, interval=0) as client,
            patch.object(client, "_request", side_effect=lambda screen, token, lane: pages[lane]) as req,
        ):
            self.today.return_value = date(2025, 5, 31)
            before = client.load("odds", RID)
            self.assertEqual(before["source_time"], time(0, 0))
            self.today.return_value = date(2025, 6, 1)
            self.assertEqual(client.load("odds", RID), before)
            self.assertEqual(req.call_count, 7)
            refreshed = client.load("odds", RID, force_refresh=True)
            self.assertEqual(refreshed["source_time"], time(13, 42))
            self.assertEqual(req.call_count, 14)

            # A pre-upgrade cache has only the SQLite timestamp, in seconds since the epoch.
            fetched = datetime(2025, 6, 1, 0, 5, tzinfo=JST).timestamp()
            client._cache.db.execute(
                "UPDATE responses SET body=?, fetched=?", (json.dumps(pages), fetched)
            )
            with patch("keibascraper.cache.time.time", return_value=fetched + 5):
                self.assertEqual(client.load("odds", RID), refreshed)
            self.assertEqual(req.call_count, 14)

    def test_not_yet_on_sale(self):
        pages = {code: HEAD + "発売前</div>" for code in "1345678"}
        data = parse_odds(pages, RID)
        self.assertEqual(set(data), ks.OddsData.__required_keys__)
        self.assertEqual(data["race_id"], RID)
        self.assertIsNone(data["source_time"])
        self.assertFalse(any(data[kind] for kind in get_args(ks.BetType)))
        pages["1"] = HEAD + "unknown</div>"
        with self.assertRaises(ks.ParseError):
            parse_odds(pages, RID)

    def test_concurrent(self):
        pages = snapshot()
        barrier = threading.Barrier(7, timeout=5)

        def fetch(screen, token, lane):
            self.assertEqual(screen, "o")
            self.assertTrue(token.startswith("pw15" + lane + "ou1005202502121120250601Z"))
            barrier.wait()
            return pages[lane]

        with patch.object(ks.Client, "_request", side_effect=fetch) as req:
            odds = ks.load("odds", RID)
            self.assertEqual(req.call_count, 7)
        self.assertEqual(odds.keys(), ks.OddsData.__required_keys__)
        self.assertEqual(odds["race_id"], RID)
        self.assertEqual(odds["source_time"], time(13, 42))
        for kind in get_args(ks.BetType):
            rows = odds[kind]
            self.assertTrue(rows)
            for row in rows:
                self.assertEqual(row.keys(), ks.Odds.__required_keys__)
                self.assertEqual(row["race_id"], odds["race_id"])
                self.assertEqual(row["source_time"], time(13, 41 if kind in ("win", "place") else 42))
        self.assertEqual(odds["win"][0]["numbers"], (1,))
        self.assertEqual(odds["bracket"][1]["numbers"], (2, 2))
        self.assertIsNone(odds["wide"][0]["odds"])
        self.assertEqual(odds["wide"][0]["odds_min"], 48.2)
        self.assertEqual(odds["trifecta"][-1]["numbers"], (3, 2, 1))
        self.assertEqual(odds["trio"][0]["odds"], 2000.4)

    def test_snapshot_counts_rows_instead_of_pages_or_markets(self):
        pages = snapshot()
        # Exacta and trifecta have 12 rows. Four smaller markets have 9 combined.
        for code in ("6", "8"):
            pages[code] = pages[code].replace("13時42分", "13時43分")
        data = parse_odds(pages, RID)
        self.assertEqual(data["source_time"], time(13, 43))
        self.assertEqual(data["win"][0]["source_time"], time(13, 41))
        self.assertEqual(data["wide"][0]["source_time"], time(13, 42))

    def test_snapshot_time_tie_and_final_markets(self):
        pages = snapshot()
        for code in ("3", "4", "5", "7", "8"):
            pages[code] = HEAD + "発売対象外</div>"
        # Win and place together tie exacta. Market order breaks the tie.
        self.assertEqual(parse_odds(pages, RID)["source_time"], time(13, 41))
        pages["1"] = pages["1"].replace("13時41分現在オッズ", "最終オッズ")
        mixed = parse_odds(pages, RID)
        self.assertEqual(mixed["win"][0]["source_time"], time(15, 40))
        self.assertEqual(mixed["exacta"][0]["source_time"], time(13, 42))
        self.assertEqual(mixed["source_time"], time(15, 40))

    def test_final_time_for_every_selection(self):
        for label in ("最終オッズ", "確定オッズ", "15時38分最終オッズ"):
            with self.subTest(label=label):
                pages = {
                    code: html.replace("13時41分現在オッズ", label).replace("13時42分現在オッズ", label)
                    for code, html in snapshot().items()
                }
                final = parse_odds(pages, RID)
                self.assertEqual(final["source_time"], time(15, 40))
                for market in get_args(ks.BetType):
                    self.assertEqual({row["source_time"] for row in final[market]}, {time(15, 40)})

    def test_final_snapshot_without_start_time(self):
        pages = {
            code: html.replace("13時41分現在", "確定")
            .replace("13時42分現在", "確定")
            .replace("15時40分", "未定")
            for code, html in snapshot().items()
        }
        missing = parse_odds(pages, RID)
        self.assertIsNone(missing["source_time"])
        self.assertIsNone(missing["win"][0]["source_time"])
        pages["3"] = pages["3"].replace("未定", "15時45分")
        final = parse_odds(pages, RID)
        self.assertEqual(final["source_time"], time(15, 45))
        for market in get_args(ks.BetType):
            self.assertEqual({row["source_time"] for row in final[market]}, {time(15, 45)})

    def test_unavailable_and_final(self):
        pages = snapshot()
        pages["3"] = pages["1"] + '<ul class="pills"><li><a onclick="pw151ou10"></a></li></ul>'
        pages["1"] = pages["1"].replace("13時41分現在オッズ", "最終オッズ").replace("3.0", "取消")
        data = parse_odds(pages, RID)
        self.assertEqual(data["bracket"], [])
        self.assertEqual(data["source_time"], time(13, 42))
        self.assertEqual(data["win"][0]["odds_note"], "取消")
        self.assertEqual(data["win"][0]["source_time"], time(15, 40))

    def test_unexpected_redirect(self):
        pages = snapshot()
        pages["3"] = pages["1"] + '<ul class="pills"><li><a onclick="pw153ou10"></a></li></ul>'
        with self.assertRaisesRegex(ks.ParseError, "screen 3"):
            parse_odds(pages, RID)

    def test_invalid(self):
        for code, old, new in [
            ("5", "48.2-54.2", "65.0-54.2"),
            ("5", "48.2-54.2", "34"),
            ("8", "2,000.4", ""),
            ("1", "tanpuku", "other"),
            ("1", "13時41分", "?"),
            ("1", "odds_fuku", "other"),
            ("1", "<tbody>", "<thead>複勝</thead><tbody>"),
        ]:
            pages = snapshot()
            pages[code] = pages[code].replace(old, new, 1)
            if old == "<tbody>":
                pages["1"] = pages["1"].replace("odds_fuku", "other")
            with self.subTest(code=code, old=old), self.assertRaises(ks.ParseError):
                parse_odds(pages, RID)

    def test_matrix_structure(self):
        pages = snapshot()
        pages["7"] = pages["7"].replace("<tbody>", "<thead><tr><th>馬番</th></tr></thead><tbody>")
        self.assertEqual(len(parse_odds(pages, RID)["trio"]), 1)
        pages["7"] = pages["7"].replace("<td>2,000.4</td>", "")
        with self.assertRaisesRegex(ks.ParseError, "trio"):
            parse_odds(pages, RID)

    def test_no_json_without_odds_storage(self):
        pages = snapshot()
        with (
            patch.object(ks.Client, "_request", side_effect=lambda screen, token, lane: pages[lane]),
            patch("keibascraper.cache.json.dumps", side_effect=AssertionError),
            patch("keibascraper.cache.json.loads", side_effect=AssertionError),
            tempfile.TemporaryDirectory() as d,
            ks.Client(cache_dir=d) as client,
        ):
            self.assertEqual(ks.load("odds", RID), client.load("odds", RID))

    def test_json_only_at_cache_boundary(self):
        pages = snapshot()
        with (
            tempfile.TemporaryDirectory() as d,
            ks.Client(cache_dir=d, cache_ttl={"odds": 60}, interval=0) as c,
            patch.object(c, "_request", side_effect=lambda screen, token, lane: pages[lane]) as req,
            patch("keibascraper.cache.json.dumps", wraps=json.dumps) as encode,
            patch("keibascraper.cache.json.loads", wraps=json.loads) as decode,
        ):
            expected = c.load("odds", RID)
            encode.assert_called_once()
            decode.assert_not_called()
            self.assertEqual(c.load("odds", RID), expected)
            decode.assert_called_once()
            self.assertEqual(req.call_count, 7)
            c._cache.db.execute("UPDATE responses SET body='[]'")
            self.assertEqual(c.load("odds", RID), expected)
            self.assertEqual(req.call_count, 14)

    def test_default_always_refreshes(self):
        pages = snapshot()
        with (
            tempfile.TemporaryDirectory() as d,
            ks.Client(cache_dir=d, interval=0) as c,
            patch.object(c, "_request", side_effect=lambda screen, token, lane: pages[lane]) as req,
        ):
            c.load("odds", RID)
            pages["1"] = pages["1"].replace("3.0", "4.5")
            self.assertEqual(c.load("odds", RID)["win"][0]["odds"], 4.5)
            self.assertEqual(req.call_count, 14)
            self.assertEqual(c.clear_cache(), 0)

    def test_batch_cache(self):
        pages = snapshot()

        def fetch(screen, token, lane):
            if lane == "7" and fail:
                raise ks.FetchError("timeout")
            return pages[lane]

        with (
            tempfile.TemporaryDirectory() as d,
            ks.Client(cache_dir=d, cache_ttl={"odds": 60}, interval=0) as c,
            patch.object(c, "_request", side_effect=fetch) as req,
        ):
            fail = True
            with self.assertRaises(ks.FetchError):
                c.load("odds", RID)
            fail = False
            req.reset_mock()
            data = c.load("odds", RID)
            pages["1"] = pages["1"].replace("3.0", "8.0")
            self.assertEqual(c.load("odds", RID), data)
            self.assertEqual(req.call_count, 7)
            self.assertEqual(c.load("odds", RID, force_refresh=True)["win"][0]["odds"], 8.0)
            self.assertEqual(req.call_count, 14)
