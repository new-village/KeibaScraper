import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Event
from unittest.mock import patch

import requests

import keibascraper as ks
from keibascraper.client import _retry_after
from keibascraper.jra import cname

from .test_records import HID, RID, fixture

MONTH = """<title>結果</title><div id="past_result"><span class="current">2025年6月</span></div>
<a onclick="pw01srl10082025021220250601/53"></a>
<a onclick="pw01srl10052025021220250601/75"></a>"""
ENTRY = """<title>出馬表 開催選択　JRA</title><a onclick="pw01drl00092026050420261213/28"></a>"""
DAY = """<title>選択</title><table><tbody><tr><th class="race_num"><a href="?CNAME=pw01sde1005202502121120250601/9A"></a>
</th></tr></tbody></table>"""
TODAY = DAY.replace("pw01sde1005202502121120250601/9A", "pw01dde0109202605040120261213/45")


@patch("keibascraper.jra.today", return_value=date(2026, 12, 12))
@patch.object(ks.Client, "_request")
class Calendar(unittest.TestCase):
    def test_month_day_cache(self, req, _):
        req.side_effect = [MONTH, MONTH, DAY, DAY.replace("052025", "082025"), MONTH, MONTH]
        with tempfile.TemporaryDirectory() as d, ks.Client(cache_dir=d) as c:
            ids = c.race_list(2025, 6)
            self.assertEqual(len(ids), 24)
            self.assertEqual(ids, c.race_list("2025", "06"))
            req.assert_called_once_with("s", "pw01skl10202506/45")
            self.assertEqual(c.race_list("2025", 6, "01"), ["2025060105021211", "2025060108021211"])
            self.assertEqual(c.race_list(2025, 6, 2), [])
            self.assertEqual(c.race_list(2025, 6, force_refresh=True), ids)
            self.assertEqual(req.call_count, 6)
            self.assertEqual(c.clear_cache("cal"), 3)

    def test_current(self, req, _):
        req.side_effect = [ENTRY, TODAY, ENTRY, MONTH.replace("2025年6月", "2026年12月"), ENTRY]
        self.assertEqual(ks.race_list(2026, 12, 13), [RID])
        self.assertEqual(ks.race_list(2026, 12, 20), [])
        self.assertEqual(len(ks.race_list(2026, 12)), 12)

    def test_meeting_href_or_explicit_empty(self, req, _):
        title = "<title>出馬表 開催選択　JRA</title>"
        req.side_effect = [
            ENTRY.replace("onclick=", "href="),
            TODAY,
            title + "開催はありません",
            title + "出馬表はまだ掲載されていません",
            title + '<a data-new="pw01drl00092026050420261213/28"></a>',
        ]
        self.assertEqual(ks.race_list(2026, 12, 13), [RID])
        self.assertEqual(ks.race_list(2026, 12, 13), [])
        self.assertEqual(ks.race_list(2026, 12, 13), [])
        with self.assertRaisesRegex(ks.ParseError, "meeting links.*2026-12-13"):
            ks.race_list(2026, 12, 13)

    def test_invalid_pages(self, req, _):
        for responses in [
            [MONTH.replace("6月", "1月")],
            [MONTH.replace("20250601", "20260601")],
            [MONTH, TODAY],
            [MONTH, MONTH],
            [MONTH.replace("pw01srl", "x")],
        ]:
            req.side_effect = responses
            with self.assertRaises(ks.ParseError):
                ks.race_list(2025, 6, 1)
        req.side_effect = [MONTH]
        with self.assertRaises(ks.ParseError):
            ks.race_list(2026, 12, 13)

    def test_fallback(self, req, _):
        error = "<title>ＤＢ検索エラー</title>"
        req.side_effect = [error, ENTRY, TODAY, fixture("entry"), error, ENTRY]
        self.assertEqual(ks.load("entry", RID)[0]["race_id"], RID)
        with self.assertRaises(ks.DataNotFoundError):
            ks.load("entry", "2026121409050401")

    def test_validation(self, req, _):
        for day in (0, 29, True, 1.2, "x"):
            with self.assertRaises(ValueError):
                ks.race_list(2025, 2, day)
        for typ, entity in [
            ("horse", RID),
            ("odds_all", RID),
            ("result", "202505021211"),
            ("result", "2025022905021211"),
            ("entry", "2025060105021213"),
        ]:
            with self.assertRaises(ValueError):
                ks.load(typ, entity)
        req.assert_not_called()
        self.assertEqual(cname("pw01sde1005202502121120250601"), "pw01sde1005202502121120250601/9A")


def response(code=200):
    r = requests.Response()
    r.status_code = code
    r._content = fixture("entry").encode("cp932", errors="replace")
    return r


class ClientTests(unittest.TestCase):
    def test_options(self):
        for options in [
            {"timeout": 0},
            {"interval": -1},
            {"retries": True},
            {"cache_ttl": []},
            {"cache_ttl": {"other": 1}},
        ]:
            with self.assertRaises(ValueError):
                ks.Client(**options)
        with ks.Client() as c:
            self.assertEqual(c.clear_cache(), 0)
            with self.assertRaises(ValueError):
                c.clear_cache("other")
            with self.assertRaises(ValueError):
                c.clear_cache(entity_id=RID)
        c.close()
        with self.assertRaises(RuntimeError):
            c.race_list(2025, 6)

    def test_cache(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ks.CacheError):
                ks.Client(cache_dir=Path(__file__))
            with (
                ks.Client(cache_dir=d, cache_ttl={"entry": 90}) as c,
                patch.object(
                    c,
                    "_request",
                    side_effect=[fixture("entry"), fixture("entry"), fixture("horse"), fixture("horse")],
                ) as req,
            ):
                c.load("entry", RID)
                c.load("entry", RID)
                val = c.load("horse", HID)
                self.assertEqual(c.load("horse", HID), val)
                self.assertEqual(req.call_count, 3)
                c._cache.db.execute("UPDATE responses SET body='broken'")
                self.assertEqual(c.load("horse", HID), val)
                self.assertEqual(req.call_count, 4)
                self.assertEqual(c.clear_cache("horse", HID), 1)
                c._cache.db.close()
                with self.assertRaises(ks.CacheError):
                    c.clear_cache()
                with self.assertRaises(ks.CacheError):
                    c.load("horse", HID)

    def test_retry_rechecks_extended_deadline(self):
        # A's 503 sets a one-second deadline. While another worker is waiting
        # for that slot, B's 429 extends the deadline to two seconds.
        sleeping, extended = Event(), Event()
        delays = []
        now = 0.0

        def sleep(delay):
            nonlocal now
            delays.append(delay)
            if len(delays) == 1:
                sleeping.set()
                self.assertTrue(extended.wait(timeout=3))
            now += delay

        limited = response(429)
        limited.headers["Retry-After"] = "2"
        with (
            ks.Client(interval=0.5, retries=0) as client,
            patch("keibascraper.client.time.monotonic", side_effect=lambda: now),
            patch("keibascraper.client.time.sleep", side_effect=sleep),
            patch("requests.Session.post", side_effect=[response(503), limited]) as post,
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            with self.assertRaises(ks.FetchError):
                client._request("o", "first", "A")
            waiting = pool.submit(client._reserve)
            self.assertTrue(sleeping.wait(timeout=3))
            try:
                with self.assertRaises(ks.FetchError):
                    client._request("o", "second", "B")
            finally:
                extended.set()
            waiting.result(timeout=3)
            self.assertEqual(delays, [1.0, 1.0])
            self.assertEqual(post.call_count, 2)
            client._reserve()
            self.assertEqual(delays[-1], 0.5)

    @patch("keibascraper.client.time.sleep")
    @patch("requests.Session.post")
    def test_transport(self, post, sleep):
        retry = response(429)
        retry.headers["Retry-After"] = "6"
        post.side_effect = [retry, response(), requests.Timeout(), response()]
        now = 0.0

        def advance(delay):
            nonlocal now
            now += delay

        sleep.side_effect = advance
        with ks.Client() as c, patch("keibascraper.client.time.monotonic", side_effect=lambda: now):
            for _ in range(2):
                self.assertEqual(c.load("entry", RID)[1][0]["weight"], 508)
        self.assertGreater(sleep.call_args_list[0].args[0], 5)
        self.assertEqual(post.call_count, 4)
        retry.headers["Retry-After"] = "bad"
        self.assertEqual(_retry_after(retry), 0)
        retry.headers["Retry-After"] = "Sat, 01 Jan 2000 00:00:00 GMT"
        self.assertEqual(_retry_after(retry), 0)
        self.assertEqual(_retry_after(response()), 0)
        for failure in [response(404), requests.exceptions.SSLError(), requests.Timeout()]:
            post.side_effect = [failure]
            with ks.Client(retries=0) as c, self.assertRaises(ks.FetchError):
                c.load("result", RID)
