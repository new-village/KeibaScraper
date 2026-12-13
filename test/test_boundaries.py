"""Offline regression tests for conversion, missing values and failure paths."""

import importlib
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests
from bs4 import BeautifulSoup

import keibascraper as ks
from keibascraper import helper
from keibascraper.cache import DEFAULT_TTL, ResponseCache
from keibascraper.client import _retry_after
from keibascraper.load import _create_session, _response_text
from keibascraper.parse import parse_html, parse_json


class TestConversions(unittest.TestCase):
    def test_distance_boundaries(self):
        for length, expected in [
            (None, None), (1399, "Sprint"), (1400, "Mile"), (1799, "Mile"),
            (1800, "Intermediate"), (2199, "Intermediate"), (2200, "Long"),
            (2799, "Long"), (2800, "Extended"),
        ]:
            with self.subTest(length=length):
                self.assertEqual(helper.classify_length(length), expected)

    def test_times(self):
        self.assertIsNone(helper.time_to_seconds(None))
        for text, expected in [
            ("", None), ("取消", None), ("1:60", None), ("1:60:03", None), ("1:2:3:4", None),
            ("1:x", None), ("58.1", "58.1"), ("1:34.5", "94.5"), ("2:39:30", "9570.0"),
        ]:
            with self.subTest(text=text):
                tag = BeautifulSoup(f"<td>{text}</td>", "html.parser").td
                self.assertEqual(helper.time_to_seconds(tag), expected)

    def test_empty_or_invalid_fields(self):
        self.assertIsNone(helper.concat("東京", None, 1600))
        self.assertIsNone(helper.fmt_date(None))
        self.assertIsNone(helper.formatter(".*", "未発表", "real"))
        self.assertIsNone(helper.formatter(r"(\d+)?", "除外", "integer"))
        self.assertEqual(helper.formatter(".*", "20,344.4", "real"), 20344.4)
        self.assertEqual(helper.zero_fill(None), 0)
        self.assertEqual(helper.zero_fill(1.5), 1.5)

    def test_legacy_weather_extraction(self):
        for body, expected in [("晴", "晴"), ('<i class="Icon_Weather" title="雨"></i>', "雨"),
                               ('<i class="Icon_Weather"></i>曇', "曇")]:
            html = BeautifulSoup(f"<div>{body}</div>", "html.parser")
            self.assertEqual(helper.get_weather(html.div), expected)

    def test_invalid_arguments(self):
        with self.assertRaises(ks.ConfigError):
            helper.load_config("../race")
        with self.assertRaises(ValueError):
            ks.create_table_sql()
        with self.assertRaises(ValueError):
            ks.load("unknown", "123")
        with self.assertRaises(ks.ConfigError):
            parse_html("odds", "<html></html>")

    def test_malformed_responses(self):
        with self.assertRaises(ks.ParseError):
            parse_html("entry", None)
        with self.assertRaisesRegex(ks.ParseError, "No elements"):
            parse_html("race", '<div class="RaceList_NameBox"></div>')
        with self.assertRaises(ks.DataNotFoundError):
            parse_json("odds", '{"data":{"odds":{}}}')
        for text in ('{"data":1}', '{"data":{"odds":{"1":{"01":1}}}}'):
            with self.assertRaises(ks.ParseError):
                parse_json("odds", text)

    def test_transport_fallbacks(self):
        loader = importlib.import_module("keibascraper.load")
        with patch.object(loader, "browser_requests", None), _create_session() as session:
            self.assertIsInstance(session, requests.Session)
        self.assertEqual(_response_text(SimpleNamespace(content="小倉".encode())), "小倉")
        self.assertEqual(_response_text(SimpleNamespace(content=b"", text="fallback")), "fallback")
        self.assertEqual(_retry_after(SimpleNamespace(headers={"Retry-After": "?"})), 0)


class TestCacheRecovery(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cache = ResponseCache(directory.name, DEFAULT_TTL)
        self.addCleanup(self.cache.close)

    def read(self, fetch, parse=str, force=False):
        return self.cache.read("entry", "123", "url", fetch, parse, force)

    def test_invalid_cached_page_is_replaced_after_success(self):
        self.read(Mock(return_value="old"))

        def parse(text):
            if text == "old":
                raise ks.ParseError("obsolete")
            return text.upper()

        fetch = Mock(return_value="new")
        self.assertEqual(self.read(fetch, parse), "NEW")
        self.assertEqual(self.read(fetch), "new")
        fetch.assert_called_once_with("url")

    def test_database_errors_are_wrapped(self):
        self.cache.db.execute("PRAGMA query_only=ON")
        with self.assertRaises(ks.CacheError):
            self.read(Mock(return_value="new"), force=True)
        with self.assertRaises(ks.CacheError):
            self.cache.clear(None, None)
        self.cache.close()
        with self.assertRaises(ks.CacheError) as error:
            self.read(Mock())
        self.assertIsInstance(error.exception.__cause__, sqlite3.Error)
