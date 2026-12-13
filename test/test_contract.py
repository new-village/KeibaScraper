"""Check the data contract across parsers, SQL and the public record types."""
import sqlite3
import unittest
from pathlib import Path
from typing import Optional, get_type_hints

import keibascraper as ks
from keibascraper.helper import load_config
from keibascraper.parse import parse_html, parse_json

RACE_ID = "202505010611"


def fixture(filename):
    return (Path(__file__).parent / "fixtures" / filename).read_text(encoding="utf-8")


class TestRecordContract(unittest.TestCase):
    def test_record_types_match_configuration_and_sql(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        types = {"integer": int, "text": str, "real": float}
        for kind, record in [
            ("race", ks.Race), ("race_db", ks.Race), ("entry", ks.Entry),
            ("result", ks.Result), ("horse", ks.Horse), ("history", ks.History),
            ("odds", ks.Odds),
        ]:
            with self.subTest(kind=kind):
                cols = load_config(kind)["columns"]
                hints = get_type_hints(record)
                db.execute(ks.create_table_sql(kind))
                sql = [(r[1], r[2].lower()) for r in db.execute(f"PRAGMA table_info({kind})")]
                self.assertEqual(sql, [(c["col_name"], c["var_type"]) for c in cols])
                self.assertEqual(list(hints), [name for name, _ in sql])
                for col in cols:
                    name = col["col_name"]
                    expected = types[col["var_type"]]
                    if (col.get("index") != "entity_id" and col.get("nullable", True)
                            and "default" not in col and not (kind == "odds" and name == "id")):
                        expected = Optional[expected]
                    self.assertEqual(hints[name], expected, name)

    def test_runner_keys_link_all_sources(self):
        rows = [parse_html(k, fixture(k + ".html"), RACE_ID)[0] for k in ("entry", "result")]
        rows.append(parse_html("history", fixture("history.html"), "2022100001")[0])
        rows.append(parse_json("odds", fixture("odds.json"), RACE_ID)[0])
        for row in rows:
            self.assertEqual((row["race_id"], row["horse_number"], row["id"]),
                             (RACE_ID, 2, RACE_ID + "02"))

    def test_same_course_and_date_from_all_sources(self):
        for abbreviation, surface in [("ダ", "ダート"), ("障", "障害"), ("芝", "芝")]:
            for kind, source in [("race", "entry"), ("race_db", "result"), ("history", "history")]:
                with self.subTest(kind=kind, surface=surface):
                    html = fixture(source + ".html").replace("芝", abbreviation)
                    row = parse_html(kind, html, RACE_ID)[0]
                    self.assertEqual(row["type"], surface)
                    self.assertEqual(row["course"], f"東京{surface}1600")
                    self.assertEqual(row["race_date"], "2025-02-16")

    def test_name_comparison_preserves_non_grade_qualifiers(self):
        for label in ("第57回有馬記念(GI)", "有馬記念", " 有馬記念（GⅠ） ", "有馬記念(G1)"):
            self.assertEqual(ks.normalize_race_name(label), "有馬記念")
        self.assertEqual(ks.normalize_race_name("第22回中山グランドジャンプ(JGI)"), "中山グランドジャンプ")
        self.assertEqual(ks.normalize_race_name("3歳未勝利(牝)"), "3歳未勝利(牝)")
        self.assertIsNone(ks.normalize_race_name(None))

    def test_prizes_use_the_same_units_but_preserve_the_source(self):
        entry = fixture("entry.html").replace("1頭", "1頭 本賞金:1350.5,540,330万円")
        result = fixture("result.html").replace("<td>1:33.5</td>", '<td>1:33.5</td><td class="txt_r">1,372.25</td>')
        history = fixture("history.html").replace("2,500.0", "1372.25")
        self.assertEqual(parse_html("race", entry, RACE_ID)[0]["max_prize"], 1350.5)
        self.assertEqual(parse_html("race_db", result, RACE_ID)[0]["max_prize"], 1372.25)
        self.assertEqual(parse_html("result", result, RACE_ID)[0]["prize"], 1372.25)
        self.assertEqual(parse_html("history", history, "2022100001")[0]["prize"], 1372.25)

    def test_history_weight_without_a_change(self):
        html = fixture("history.html").replace("452(+2)", "430")
        row = parse_html("history", html, "1994108729")[0]
        self.assertEqual((row["weight"], row["weight_diff"]), (430, None))

    def test_entry_weight_before_and_after_announcement(self):
        for text, expected in [("---", (None, None)), ("452", (452, None)),
                               ("452<small>(+2)</small>", (452, 2)), ("452(0)", (452, 0))]:
            with self.subTest(text=text):
                page = fixture("entry.html").replace("</tr>", f'<td class="Weight">{text}</td></tr>')
                entry = parse_html("entry", page, RACE_ID)[0]
                self.assertEqual((entry["weight"], entry["weight_diff"]), expected)
