"""No external services or persistent login counters in these tests."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

import keibascraper as ks
from checks.pat_login_guard import login_once


@unittest.skipUnless(os.name == "posix", "Login guard requires POSIX locking")
class LoginGuardTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = patch.object(Path, "home", return_value=Path(tmp.name))
        home.start()
        self.addCleanup(home.stop)

    def test_uncertain_and_failed_login_stop_further_attempts(self):
        verify = Mock(side_effect=[requests.Timeout("private"), False, True])
        for count in ("1/2", "2/2", "stopped"):
            with self.assertRaisesRegex(ks.PatError, count) as error:
                login_once(verify)
            self.assertIsNone(error.exception.__context__)
        self.assertEqual(verify.call_count, 2)

    def test_only_success_resets(self):
        with self.assertRaisesRegex(ks.PatError, "1/2"):
            login_once(lambda: False)
        login_once(lambda: True)
        with self.assertRaisesRegex(ks.PatError, "1/2"):
            login_once(lambda: 1)

    def test_no_overlap_and_interruption_counts(self):
        verify = Mock()

        def interrupted():
            with self.assertRaisesRegex(ks.PatError, "active"):
                login_once(verify)
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            login_once(interrupted)
        verify.assert_not_called()
        with self.assertRaisesRegex(ks.PatError, "2/2"):
            login_once(lambda: False)

    def read_only(self):
        from contextlib import redirect_stdout
        from io import StringIO

        from checks import pat_live
        from test.test_pat import client
        from test.test_pat_http import HttpFlowTests

        flow = HttpFlowTests()
        flow.setUp()
        self.addCleanup(flow.doCleanups)
        keys = ["PAT_SUBSCRIBER_ID", "PAT_PIN", "PAT_PARS_NUMBER", "PAT_INET_ID"]
        values = dict(zip(keys, client()._credentials))

        def run():
            out = StringIO()
            with patch.dict(os.environ, values), redirect_stdout(out):
                code = pat_live.main()
            self.assertNotIn("2500", out.getvalue())
            self.assertNotIn("0012", out.getvalue())
            return code, out.getvalue()

        return flow, run

    def test_smoke_test_one_attempt_and_no_trade(self):
        flow, run = self.read_only()
        code, status = run()
        self.assertEqual(code, 0)
        self.assertIn("Session closed", status)
        self.assertEqual(
            flow.events, ["first", "member", "script", "1001", "1002", "1003", "3003", "3003", "3001"]
        )

    def test_closed_denied_and_two_failures(self):
        flow, run = self.read_only()
        for reply, message in [(403, "denied"), ("投票受付時間外".encode("euc_jp"), "outside")]:
            with patch.dict(flow.served, first=reply):
                self.assertIn(message, run()[1])
        self.assertEqual(flow.events, ["first", "first"])
        flow.served["1001"] = requests.Timeout("private")
        for count in ("1/2", "2/2", "stopped"):
            code, output = run()
            self.assertEqual(code, 1)
            self.assertIn(count, output)
            self.assertNotIn("private", output)
        self.assertEqual(flow.events.count("first"), 4)
        self.assertEqual(flow.events.count("1001"), 2)
