"""Exercise every loader with small, synthetic responses and no network access."""
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

import keibascraper as ks
from keibascraper.load import BaseLoader, CalendarLoader
from keibascraper.parse import parse_html, parse_json


RACE = "202505010611"
HORSE = "2022100001"


def fixture(name):
    return (Path(__file__).parent / "fixtures" / name).read_text(encoding="utf-8")


class TestOfflineLoaders(unittest.TestCase):
    def load(self, kind, *files):
        with patch.object(BaseLoader, "load_contents", side_effect=[fixture(f) for f in files]):
            return ks.load(kind, HORSE if kind == "horse" else RACE)

    def test_calendar(self):
        with patch.object(CalendarLoader, "load_contents", return_value=fixture("cal.html")):
            self.assertIn(RACE, ks.race_list(2025, 2))

    def test_entry(self):
        races, entries = self.load("entry", "entry.html")
        self.assertEqual(races[0]["race_date"], "2025-02-16")
        self.assertEqual(races[0]["course"], "東京芝1600")
        self.assertEqual(races[0]["weather"], "小雨")
        self.assertEqual(races[0]["condition"], "稍重")
        self.assertEqual(entries[0]["horse_id"], HORSE)
        self.assertEqual(entries[0]["id"], RACE + "02")

    def test_weather_fallbacks(self):
        html = fixture("entry.html").replace("</span> 稍重", "</span>晴 稍重")
        for icon, expected in [('aria-label="不明" title="曇"', "曇"),
                               ('title=""', "晴"), ('aria-label="小雪"', "小雪")]:
            with self.subTest(icon=icon):
                page = html.replace('aria-label="小雨" title="雨"', icon)
                self.assertEqual(parse_html("race", page, RACE)[0]["weather"], expected)

    def test_result_and_sqlite(self):
        race, results = self.load("result", "result.html")
        self.assertEqual(race[0]["condition"], "稍重")
        self.assertEqual(race[0]["race_time"], "15:35")
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute(ks.create_table_sql("result"))
        row = results[0]
        db.execute("INSERT INTO result VALUES (" + ",".join("?" for _ in row) + ")", tuple(row.values()))
        self.assertEqual(db.execute("SELECT id, rap_time, diff_time, prize FROM result").fetchone(),
                         (RACE + "02", 93.5, 0.0, 0))

    def test_horse_and_history(self):
        horses, history = self.load("horse", "horse.html", "history.html")
        self.assertEqual(horses[0]["father_name"], "テスト父")
        self.assertEqual(horses[0]["f_father_name"], "Example Horse")
        self.assertEqual(history[0]["id"], RACE + "02")
        self.assertEqual(history[0]["weight"], 452)
        self.assertEqual(history[0]["prize"], 2500.0)

    def test_odds(self):
        odds = self.load("odds", "odds.json")
        self.assertEqual(odds[0]["id"], RACE + "02")
        self.assertEqual(odds[0]["show_max"], 1.3)

    def test_missing_data_and_wrong_race(self):
        with self.assertRaises(ks.DataNotFoundError):
            parse_html("race_db", fixture("result.html"), RACE[:-1] + "2")
        with self.assertRaises(ks.DataNotFoundError):
            parse_html("result", '<table class="race_table_01 nk_tb_common"><tr></tr></table>', RACE)
        with self.assertRaises(ks.DataNotFoundError):
            parse_json("odds", '{"data":{}}', RACE)

    def test_bad_response_preserves_context(self):
        with self.assertRaisesRegex(ks.ParseError, RACE) as error:
            parse_html("race", fixture("entry.html").replace("20250216", "20250230"), RACE)
        self.assertIsInstance(error.exception.__cause__, ValueError)
        for payload in ("{", "[]", '{"data":{"odds":"malformed"}}'):
            with self.assertRaisesRegex(ks.ParseError, RACE):
                parse_json("odds", payload, RACE)
