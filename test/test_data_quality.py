import json
import unittest

from keibascraper.helper import create_uid
from keibascraper.parse import parse_html, parse_json


class TestOddsByHorse(unittest.TestCase):
    def parse(self, odds):
        payload = json.dumps({"data": {"odds": odds}})
        return parse_json("odds", payload, "202210040602")

    def test_reordered_show_odds(self):
        rows = self.parse({
            "1": {"02": ["3.4"], "01": ["2.5"]},
            "2": {"01": ["1.2", "1.9"], "02": ["4.1", "5.5"]},
        })
        self.assertEqual([r["horse_number"] for r in rows], [2, 1])
        self.assertEqual(list(rows[0]), ["race_id", "horse_number", "win", "show_min", "show_max", "id"])
        self.assertEqual(rows[0], {
            "race_id": "202210040602", "horse_number": 2,
            "win": 3.4, "show_min": 4.1, "show_max": 5.5, "id": "20221004060202",
        })

    def test_partial_markets_keep_their_horse_numbers(self):
        rows = self.parse({
            "1": {"01": ["2.5"], "03": ["5.0"]},
            "2": {"3": ["2.0", "3.0"], "04": ["1.1", "1.5"]},
        })
        self.assertEqual(
            [(r["horse_number"], r["win"], r["show_min"], r["show_max"]) for r in rows],
            [(1, 2.5, None, None), (3, 5.0, 2.0, 3.0), (4, None, 1.1, 1.5)],
        )

    def test_missing_win_market(self):
        rows = self.parse({"2": {"02": ["1.2", "1.4"]}})
        self.assertEqual(rows[0]["id"], "20221004060202")
        self.assertIsNone(rows[0]["win"])

    def test_unidentified_prices_do_not_create_ids(self):
        rows = self.parse({"1": {"": ["1.5"], "00": ["2.0"], "05": ["3.0"]}})
        self.assertEqual([r["id"] for r in rows], ["20221004060205"])

    def test_empty_odds_have_no_synthetic_row(self):
        with self.assertRaisesRegex(RuntimeError, "No valid data found"):
            self.parse({"1": {}, "2": {}})


class TestRaceResults(unittest.TestCase):
    def results(self, *runners):
        rows = "".join(
            f"<tr><td>{rank}</td><td>1</td><td>{number}</td>"
            f"<td></td><td></td><td></td><td></td><td>{time}</td></tr>"
            for rank, number, time in runners
        )
        html = f'<table class="race_table_01 nk_tb_common">{rows}</table>'
        return parse_html("result", html, "202210040602")

    def test_winner_after_runner_up_and_dead_heat(self):
        self.results((1, 1, "2:00.0"))
        rows = self.results((3, 1, "1:31.5"), (1, 2, "1:30.0"), (1, 3, "1:30.0"))
        self.assertEqual([r["diff_time"] for r in rows], [1.5, 0.0, 0.0])

    def test_no_winner_time_carries_over_from_another_page(self):
        self.results((1, 1, "1:30.0"))
        rows = self.results((1, 2, ""), (2, 1, "2:01.0"))
        self.assertEqual([r["diff_time"] for r in rows], [None, None])
        self.assertIsNone(self.results((2, 3, "1:31.0"))[0]["diff_time"])

    def test_missing_horse_number_preserves_result_without_fake_id(self):
        row = self.results((1, "", "1:30.0"))[0]
        self.assertIsNone(row["id"])
        self.assertEqual(row["rank"], 1)

    def test_uid_requires_both_parts(self):
        for parts in [(None, 3), ("", 3), ("202210040602", None), ("202210040602", "")]:
            with self.subTest(parts=parts):
                self.assertIsNone(create_uid(*parts))
        self.assertEqual(create_uid("2020C8100404", 7), "2020C810040407")
