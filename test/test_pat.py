"""No real credentials or PAT traffic. Only the fake screen can receive a submission."""

import pickle
import unittest
from contextlib import ExitStack
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import Mock, patch

import keibascraper as ks
from keibascraper import pat
from keibascraper._pat_browser import _browser, _integer

RID = "2025060105021211"
WIN = ks.PatBet(bet_type="win", numbers=(3,), amount_yen=100)
PAIR = ks.PatBet(bet_type="quinella", numbers=(6, 3), amount_yen=200)


def client(**overrides):
    # Synthetic values used only with the fake browser or an offline .invalid origin.
    values = {
        "subscriber_id": "5" + "0" * 7,
        "pin": "0" * 4,
        "pars_number": "0" + "1" * 3,
        "inet_id": "X" * 8,
    }
    return ks.PatClient(**(values | overrides))


class PatTests(unittest.TestCase):
    def setUp(self):
        self.enter_patch("keibascraper.jra.today", return_value=date(2025, 6, 1))
        self.entry = self.enter_patch("keibascraper.client.Client.load")
        self.browser = self.enter_patch("keibascraper.pat.PatPage", autospec=True)
        self.ui = self.browser.return_value

    def enter_patch(self, *args, **kwargs):
        mock = patch(*args, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    def test_credentials(self):
        for key, val in (
            ("pin", 1234),
            ("pars_number", "０" * 4),
            ("inet_id", "a" * 7 + "!"),
            ("subscriber_id", "0" * 7),
            ("subscriber_id", "55" + "0" * 6),
            ("subscriber_id", "2" * 8),
            ("inet_id", "O" * 8),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                client(**{key: val})
        self.browser.assert_not_called()
        obj = client()
        self.assertNotIn("X" * 8, repr(obj))
        with self.assertRaises(TypeError):
            pickle.dumps(obj)
        with self.assertRaises(ks.PatError):
            obj.history()
        with obj as session:
            self.assertIs(session, obj)
            self.assertIsNone(obj._credentials)
            self.ui.login.assert_called_once()
            with self.assertRaises(ks.PatError):
                obj.__enter__()
        obj.close()
        self.ui.logout.assert_called_once()
        self.ui.confirm.assert_not_called()
        with self.assertRaises(ks.PatError):
            obj.balance()
        with self.assertRaises(ks.PatError):
            obj.__enter__()

    def test_cleanup_and_no_error_details(self):
        for call in [self.browser, self.ui.login, self.ui.balance, self.ui.history, self.ui.prepare]:
            self.browser.reset_mock(side_effect=True)
            self.ui.reset_mock(side_effect=True)
            call.side_effect = RuntimeError("sensitive data")
            obj = client()
            closed = Mock()
            obj._stack.callback(closed)
            with self.subTest(method=call), self.assertRaises(ks.PatError) as caught, obj:
                obj.balance()
                obj.history()
                obj.purchase(RID, [WIN])
            call.assert_called_once()
            closed.assert_called_once()
            self.assertIsNone(obj._credentials)
            self.assertIsNone(caught.exception.__context__)
            self.assertNotIn("sensitive", str(caught.exception))
            self.ui.confirm.assert_not_called()

    def test_success_and_shutdown(self):
        self.ui.balance.return_value = 3000
        self.ui.history.return_value = [
            ks.PatReceipt(category="JRA", receipt_number="0001", received_at=time(10))
        ]
        self.ui.logout.side_effect = RuntimeError("logout error")
        self.ui.confirm.return_value = "0001"
        with client() as session:
            self.assertEqual(session.balance(), 3000)
            result = session.purchase(RID, [WIN, PAIR])
            self.assertEqual(result["status"], "accepted")
            self.assertEqual(result["receipt_number"], "0001")
            self.assertEqual(result["total_amount_yen"], 300)
            self.assertEqual(result["bets"][1]["numbers"], (3, 6))
            self.assertEqual(PAIR["numbers"], (6, 3))
            self.assertEqual(session.history()[0]["receipt_number"], "0001")
        self.entry.assert_called_once_with("entry", RID)
        self.ui.confirm.assert_called_once()
        self.ui.logout.assert_called_once()

    def test_order_validation(self):
        bad = [
            [],
            [WIN] * 256,
            [WIN, WIN],
            [PAIR, PAIR | {"numbers": (3, 6)}],
            [{}],
            [WIN | {"bet_type": "other"}],
            [WIN | {"numbers": (True,)}],
            [WIN | {"numbers": [5]}],
            [WIN | {"numbers": (0,)}],
            [WIN | {"numbers": (19,)}],
            [WIN | {"numbers": ()}],
            [PAIR | {"numbers": (2, 2)}],
            [PAIR | {"bet_type": "bracket", "numbers": (2, 9)}],
            [WIN | {"amount_yen": 999900}, PAIR],
        ]
        bad.extend([WIN | {"amount_yen": n}] for n in (0, -100, 99, 101, 1000000, True, 100.0))
        with client() as session:
            for bets in bad:
                with self.subTest(bets=bets[:1]), self.assertRaises(ValueError):
                    session.purchase(RID, bets)
            with self.assertRaises(ValueError):
                session.purchase("20260522XLW5Q23W", [WIN])
            for rid in ("2025053105021111", "2025060305021211"):
                with self.assertRaises(ks.PatError):
                    session.purchase(rid, [WIN])
            self.entry.assert_not_called()
            self.entry.side_effect = ks.ParseError("wrong meeting")
            with self.assertRaises(ks.PatError):
                session.purchase(RID, [WIN])
        self.ui.prepare.assert_not_called()
        self.ui.confirm.assert_not_called()

    def test_confirmation_deadline(self):
        now = datetime.now(timezone.utc)
        deadline = now + timedelta(minutes=2)
        with client() as session:
            with self.assertRaises(ValueError):
                session.purchase(RID, [WIN], confirm_before=now.replace(tzinfo=None))
            with self.assertRaises(ks.PatError):
                session.purchase(RID, [WIN], confirm_before=now)
            self.entry.assert_not_called()
            with (
                patch("keibascraper.pat._now", side_effect=[now, deadline]),
                self.assertRaises(ks.PatError),
            ):
                session.purchase(RID, [WIN], confirm_before=deadline)
            self.ui.prepare.assert_called_once()
            self.ui.confirm.assert_not_called()

    def test_order_limit(self):
        self.assertEqual(len(pat._bets([WIN, PAIR | {"amount_yen": 999900}])), 2)

    def test_debug_logging_disabled(self):
        with (
            patch.dict("os.environ", DEBUGP=""),
            self.assertRaisesRegex(RuntimeError, "debug"),
            ExitStack() as stack,
        ):
            _browser(stack)

    def test_markets(self):
        for kind, nums in (
            ("place", (1,)),
            ("bracket", (8, 8)),
            ("wide", (4, 3)),
            ("trio", (9, 8, 5)),
            ("exacta", (3, 1)),
            ("trifecta", (5, 3, 1)),
        ):
            bet = ks.PatBet(bet_type=kind, numbers=nums, amount_yen=100)
            expected = nums if kind in ("exacta", "trifecta") else tuple(sorted(nums))
            self.assertEqual(pat._bets([bet])[0]["numbers"], expected)

    def test_stop_after_ambiguous_order(self):
        self.ui.confirm.side_effect = TimeoutError("response lost")
        self.ui.history.return_value = []
        with client() as session:
            order = session.purchase(RID, [WIN])
            self.assertEqual(order["status"], "unknown")
            self.assertIsNone(order["receipt_number"])
            self.assertEqual(session.history(), [])
            with self.assertRaises(ks.PatError):
                session.purchase(RID, [WIN])
        self.ui.prepare.assert_called_once()
        self.ui.confirm.assert_called_once()

    def test_partial_cart_is_not_reused(self):
        self.ui.prepare.side_effect = RuntimeError("cart mismatch")
        with client() as session:
            for _ in range(2):
                with self.assertRaises(ks.PatError):
                    session.purchase(RID, [WIN])
        self.ui.prepare.assert_called_once()
        self.ui.confirm.assert_not_called()

    def test_malformed_amounts(self):
        for text in ["円", "1,23円", "100.00円", "△100円", "100万円"]:
            with self.assertRaises(ValueError):
                _integer(text, "円")

    def test_deposit_validation(self):
        self.ui.deposit.return_value = ks.PatDeposit(
            status="accepted", deposit_number=1, amount_yen=5000, receipt_id="000000001"
        )
        with client() as session:
            for value in (-100, 0, 1, 101, 5100, 100.0, True, "1000"):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    session.deposit(value)
            self.ui.deposit.assert_not_called()
            self.assertEqual(session.deposit(5000)["amount_yen"], 5000)
            with self.assertRaises(ValueError):
                session.deposit(100)
        self.ui.deposit.assert_called_once_with(5000, 0)
        self.ui.confirm.assert_not_called()

    def test_failed_deposit_does_not_leak_or_resubmit(self):
        self.ui.deposit.side_effect = RuntimeError("sensitive data")
        with client() as session:
            for _ in range(2):
                with self.assertRaises(ks.PatError) as caught:
                    session.deposit(1000)
                self.assertIsNone(caught.exception.__context__)
                self.assertNotIn("sensitive", str(caught.exception))
        self.ui.deposit.assert_called_once()
