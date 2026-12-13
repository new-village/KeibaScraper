"""Client behavior without network traffic or real delays."""
import tempfile
import unittest
from email.utils import formatdate
from pathlib import Path
from unittest.mock import call, patch

import requests

import keibascraper as ks
from keibascraper.client import browser_requests

RACE = "202505010611"
HORSE = "2022100001"


def fixture(name):
    return (Path(__file__).parent / "fixtures" / name).read_text(encoding="utf-8")


def response(body="", status=200, retry_after=None):
    result = requests.Response()
    result.status_code = status
    result._content = body.encode("utf-8")
    result.url = "https://example.org/"
    if retry_after is not None:
        result.headers["Retry-After"] = retry_after
    return result


class TestClient(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.factory = self.mock("keibascraper.client._create_session")
        self.session = self.factory.return_value
        self.calendar = self.mock("keibascraper.client.requests.Session").return_value
        self.clock = self.mock("keibascraper.client.time")
        self.clock.monotonic.return_value = 100
        self.clock.time.return_value = 1000
        self.clock.sleep.side_effect = self.advance

    def mock(self, path):
        replacement = patch(path)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def advance(self, seconds):
        self.clock.monotonic.return_value += seconds
        self.clock.time.return_value += seconds

    def test_session_lifecycle_and_interval(self):
        self.session.get.side_effect = [response(fixture("entry.html")), response(fixture("odds.json"))]
        with ks.Client(interval=3, timeout=10) as client:
            self.factory.assert_not_called()
            client.load("entry", RACE)
            self.advance(1)
            client.load("odds", RACE)
            self.assertEqual(client.clear_cache(), 0)
        self.factory.assert_called_once_with()
        self.clock.sleep.assert_called_once_with(2)
        self.assertEqual(self.session.get.call_args.kwargs["timeout"], 10)
        client.close()
        self.session.close.assert_called_once_with()
        with self.assertRaisesRegex(RuntimeError, "closed"):
            client.load("entry", RACE)

    def test_calendar_has_separate_session_and_shared_interval(self):
        self.session.get.return_value = response(fixture("entry.html"))
        self.calendar.get.return_value = response(fixture("cal.html"))
        with ks.Client(cache_dir=self.folder, interval=4) as client:
            client.load("entry", RACE)
            self.assertIn(RACE, client.race_list(2025, 2))
            client.race_list(2025, 2)
            self.clock.sleep.assert_called_once_with(4)
            client.race_list(2025, 2, force_refresh=True)
            self.assertEqual(client.clear_cache("cal", "2025-02"), 1)
        self.assertEqual(self.calendar.get.call_count, 2)
        self.calendar.close.assert_called_once_with()
        self.session.close.assert_called_once_with()

    def test_cache_persists_and_reparses_without_opening_a_session(self):
        self.session.get.return_value = response(fixture("result.html"))
        with ks.Client(cache_dir=self.folder) as client:
            race, _ = client.load("result", RACE)
            race[0]["race_name"] = "edited"
        with ks.Client(cache_dir=self.folder) as client:
            cached, _ = client.load("result", RACE)
            self.assertEqual(cached[0]["race_name"], "テスト記念")
        self.factory.assert_called_once_with()
        self.session.get.assert_called_once()
        self.clock.sleep.assert_not_called()

    def test_expiry_and_refresh(self):
        body = fixture("entry.html")
        self.session.get.side_effect = [
            response(body.replace("テスト記念", name)) for name in ("A", "B", "C")
        ]
        now = self.mock("keibascraper.cache.time")
        now.time.return_value = 1000
        with ks.Client(cache_dir=self.folder, cache_ttl={"entry": 10}) as client:
            def name(**kwargs):
                return client.load("entry", RACE, **kwargs)[0][0]["race_name"]
            self.assertEqual(name(), "A")
            now.time.return_value += 9
            self.assertEqual(name(), "A")
            self.assertEqual(name(force_refresh=True), "B")
            now.time.return_value += 10
            self.assertEqual(name(), "C")
        self.assertEqual(self.session.get.call_count, 3)

    def test_failed_refresh_keeps_last_good_page(self):
        self.session.get.side_effect = [
            response(fixture("entry.html")), response("no data"), response(status=404)
        ]
        with ks.Client(cache_dir=self.folder) as client:
            initial = client.load("entry", RACE)
            for error in (ks.DataNotFoundError, ks.FetchError):
                with self.assertRaises(error):
                    client.load("entry", RACE, force_refresh=True)
                self.assertEqual(client.load("entry", RACE), initial)
        self.assertEqual(self.session.get.call_count, 3)

    def test_odds_opt_in_and_zero_ttl(self):
        self.session.get.return_value = response(fixture("odds.json"))
        for ttl, count in [(None, 2), ({"odds": 60}, 1), ({"odds": 0}, 2)]:
            self.session.get.reset_mock()
            with ks.Client(cache_dir=self.folder, cache_ttl=ttl) as client:
                client.load("odds", RACE)
                client.load("odds", RACE)
                self.assertEqual(self.session.get.call_count, count)

    def test_horse_pages_have_independent_lifetimes(self):
        self.session.get.side_effect = [response(fixture(f + ".html")) for f in
                                        ("horse", "history", "history", "horse", "history")]
        with ks.Client(cache_dir=self.folder, cache_ttl={"history": 0}) as client:
            client.load("horse", HORSE)
            client.load("horse", HORSE)
            self.assertEqual(self.session.get.call_count, 3)
            client.load("horse", HORSE, force_refresh=True)
            self.assertEqual(self.session.get.call_count, 5)

    def test_selective_clear_does_not_affect_other_files(self):
        other = self.folder / "keep.txt"
        other.write_text("keep")
        self.session.get.side_effect = [response(fixture(f + ".html")) for f in
                                        ("entry", "entry", "horse", "history", "result")]
        with ks.Client(cache_dir=self.folder) as client:
            client.load("entry", RACE)
            client.load("entry", "another")
            client.load("horse", HORSE)
            client.load("result", RACE)
            self.assertEqual(client.clear_cache("horse", HORSE), 2)
            self.assertEqual(client.clear_cache("entry", RACE), 1)
            client.load("entry", "another")
            self.assertEqual(client.clear_cache("entry"), 1)
            self.assertEqual(client.clear_cache(), 1)
            self.assertEqual(client.clear_cache(), 0)
        self.assertEqual(other.read_text(), "keep")

    def test_retry_after_and_backoff(self):
        self.session.get.side_effect = [
            response(status=429, retry_after="5"), requests.Timeout("timeout"),
            response(status=503, retry_after=formatdate(1013, usegmt=True)),
            response(fixture("odds.json")),
        ]
        with ks.Client(interval=1, retries=3) as client:
            self.assertEqual(client.load("odds", RACE)[0]["win"], 1.5)
        self.assertEqual(self.clock.sleep.call_args_list, [call(5), call(2), call(6)])

    def test_zero_retries_disables_retrying(self):
        self.session.get.side_effect = requests.Timeout("no response")
        with self.assertRaises(ks.FetchError), ks.Client(retries=0) as client:
            client.load("result", RACE)
        self.session.get.assert_called_once()
        self.clock.sleep.assert_not_called()

    def test_timeout_with_no_http_status_is_transient(self):
        self.session.get.side_effect = [
            requests.Timeout("timeout", response=response(status=0)), response(fixture("odds.json"))
        ]
        with ks.Client(interval=0, retries=1) as client:
            client.load("odds", RACE)
        self.clock.sleep.assert_called_once_with(1)

    def test_retry_limit_preserves_cause_and_closes_session(self):
        self.session.get.side_effect = requests.ConnectionError("offline")
        with self.assertRaises(ks.FetchError) as error, ks.Client(interval=0, retries=2) as client:
            client.load("result", RACE)
        self.assertEqual(self.session.get.call_count, 3)
        self.assertEqual(self.clock.sleep.call_args_list, [call(1), call(2)])
        self.assertIsInstance(error.exception.__cause__, requests.ConnectionError)
        self.session.close.assert_called_once_with()

    def test_permanent_errors_are_not_retried(self):
        for outcome, error in [
            (response(status=403), ks.FetchError),
            (requests.exceptions.SSLError("certificate"), ks.FetchError),
            (response("bad json"), ks.ParseError),
        ]:
            self.session.get.reset_mock()
            self.session.get.side_effect = [outcome]
            with self.assertRaises(error), ks.Client(retries=3) as client:
                client.load("odds", RACE)
            self.session.get.assert_called_once()
        self.clock.sleep.assert_not_called()

    @unittest.skipIf(browser_requests is None, "curl_cffi is not installed")
    def test_browser_timeout_is_retried(self):
        self.session.get.side_effect = [
            browser_requests.exceptions.Timeout("timeout"), response(fixture("odds.json"))
        ]
        with ks.Client(interval=3) as client:
            client.load("odds", RACE)
        self.clock.sleep.assert_called_once_with(3)

    def test_invalid_settings(self):
        for kwargs in ({"retries": -1}, {"retries": True}, {"interval": float("nan")},
                       {"timeout": 0}, {"cache_ttl": {"entry": -1}}, {"cache_ttl": {"typo": 5}}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                ks.Client(**kwargs)
        with ks.Client() as client:
            with self.assertRaises(ValueError):
                client.clear_cache(entity_id=RACE)
            with self.assertRaises(ValueError):
                client.clear_cache("typo")
        self.factory.assert_not_called()

    def test_cache_open_failure(self):
        with self.assertRaises(ks.CacheError):
            ks.Client(cache_dir=Path(__file__))
