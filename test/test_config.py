import json
import sqlite3
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import keibascraper as ks
from keibascraper.helper import load_config
from keibascraper.parse import parse_html


def config(*columns):
    return {
        "property": {"entry": "sample", "mode": "html", "url": "https://example.org/{ID}",
                     "selector": "tr", "validator": "tr"},
        "columns": [{"col_name": "number", "var_type": "integer", "selector": "td"}, *columns],
    }


class TestConfig(unittest.TestCase):
    def test_packaged_rules(self):
        paths = list((Path(ks.__file__).parent / "config").glob("*.json"))
        self.assertGreaterEqual(len(paths), 8)
        for path in paths:
            with self.subTest(name=path.stem):
                ks.validate_config(json.loads(path.read_text(encoding="utf-8")), path.stem)

    def test_unknown_config(self):
        with self.assertRaises(ks.ConfigError):
            load_config("unknown")

    def test_invalid_html_rules_identify_column(self):
        for options in [
            {"var_type": "date"}, {"selector": "["}, {"reg": "("}, {"nullable": 0},
            {"db_index": "yes"}, {"primary_key": 1}, {"description": []},
            {"allowed_values": ["2"]}, {"default": True}, {"default": 3, "allowed_values": [4]},
            {"default": None, "nullable": False}, {"attribute": []}, {"soruces": []},
            {"pre_func": {"name": "unknown", "args": ["number"]}},
            {"post_func": {"name": "create_uid", "args": ["number"]}},
            {"post_func": {"name": "concat", "args": ["unknown"]}},
        ]:
            with self.subTest(options=options):
                rules = config()
                rules["columns"][0].update(options)
                with self.assertRaisesRegex(ks.ConfigError, "sample.number"):
                    ks.validate_config(rules, "sample")

    def test_invalid_sources(self):
        for sources in (None, [], [None], [{}], [{"selector": "["}], [{"selector": "b", "attr": "title"}]):
            rules = config({"col_name": "name", "var_type": "text", "sources": sources})
            with self.subTest(sources=sources), self.assertRaisesRegex(ks.ConfigError, "sample.name"):
                ks.validate_config(rules, "sample")

    def test_invalid_url_template(self):
        rules = config()
        rules["property"]["url"] = "https://example.org/{typo}"
        with self.assertRaisesRegex(ks.ConfigError, "property.url"):
            ks.validate_config(rules)

    def test_invalid_json_rules(self):
        bad = deepcopy(load_config("odds"))
        bad["property"]["row_key"] = "missing"
        with self.assertRaisesRegex(ks.ConfigError, "row_key"):
            ks.validate_config(bad)
        bad = deepcopy(load_config("odds"))
        bad["columns"][2]["selector"] = ".["
        with self.assertRaisesRegex(ks.ConfigError, "win"):
            ks.validate_config(bad)

    def test_bad_structure_and_duplicate_keys(self):
        duplicate = config({"col_name": "Number", "selector": "th", "var_type": "text"})
        two_keys = config({"col_name": "id", "selector": "th", "var_type": "text"})
        two_keys["columns"][0]["primary_key"] = True
        for rules in (None, {}, {"columns": []}, duplicate, two_keys):
            with self.subTest(rules=rules), self.assertRaises(ks.ConfigError):
                ks.validate_config(rules)

    def test_default_required_and_allowed_values(self):
        rules = config({"col_name": "name", "selector": "b", "var_type": "text",
                        "attribute": "title", "default": "unknown", "allowed_values": ["unknown", "A"]})
        rules["columns"][0]["nullable"] = False
        ks.validate_config(rules)
        with patch("keibascraper.parse.load_config", return_value=rules):
            self.assertEqual(parse_html("sample", "<tr><td>0</td></tr>"),
                             [{"number": 0, "name": "unknown"}])
            with self.assertRaisesRegex(ks.ValidationError, "number"):
                parse_html("sample", '<tr><b title="A"></b></tr>')
            with self.assertRaisesRegex(ks.ValidationError, "name"):
                parse_html("sample", '<tr><td>1</td><b title="B"></b></tr>')

    def test_sql_metadata(self):
        rules = config({"col_name": "name", "var_type": "text", "selector": "b", "db_index": True})
        rules["columns"][0].update(primary_key=True, nullable=False)
        ks.validate_config(rules)
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        with patch("keibascraper.helper.load_config", return_value=rules):
            db.execute(ks.create_table_sql("entry"))
            db.executescript(ks.create_index_sql("entry"))
        self.assertEqual(db.execute("PRAGMA table_info(entry)").fetchone()[3:], (1, None, 1))
        self.assertEqual(db.execute("PRAGMA index_info(idx_entry_name)").fetchone()[2], "name")

    def test_error_compatibility(self):
        for error in (ks.ConfigError, ks.FetchError, ks.DataNotFoundError, ks.ParseError, ks.ValidationError):
            self.assertTrue(issubclass(error, ks.KeibaScraperError))
            self.assertTrue(issubclass(error, RuntimeError))
