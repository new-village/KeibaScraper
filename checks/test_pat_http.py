"""Exercise the draft HTTP path with synthetic data only, including lost replies."""

import json
import os
import unittest
from contextlib import ExitStack
from datetime import date, time
from itertools import combinations, combinations_with_replacement, permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

import keibascraper as ks
from checks import pat_http as pat
from checks.pat_demo import ORIGIN, offline
from checks.pat_login_guard import login_once
from test.test_pat import RID, WIN, client

LIMIT = "00012" + "0000000025" + "123456"
DAY = {"erc": "000", "mzj": LIMIT, "ukn": "0001", "ub": ["0012081500"]}
RACE = "1200030" + "F" * 19
GUIDE = {"erc": "000", "mg": ["A510212000"], "jg": [[RACE] * 11]}
FRAMES = {1: 1, 2: 2, 3: 3}
CARD = {"erc": "000", "de": [f"{i},{i:02d}" + "," * 14 for i in FRAMES]}
LINE = "100005B101200000000000000001"
CART = {"erc": "000", "nb": [LINE], "tot": "000000000100"}
ACCEPTED = dict(CART, sbn="00001", uk="0012", rti="0815", ss=None, ch=None)


class DataTests(unittest.TestCase):
    def test_landing_is_not_authentication(self):
        response = requests.Response()
        response.status_code = 200
        response._content = b'<input name="inetid">'
        pat.check_landing(response)
        for encoding in ("cp932", "utf-8"):
            response._content = "ただいまの時間は投票受付時間外です。".encode(encoding)
            with self.assertRaisesRegex(ks.PatError, "outside"):
                pat.check_landing(response)
        response.status_code = 403
        with self.assertRaisesRegex(ks.PatError, "denied"):
            pat.check_landing(response)
        response.status_code = 200
        response._content = b""
        with self.assertRaisesRegex(ks.PatError, "Unrecognized"):
            pat.check_landing(response)

    def test_bom_categories_amount_units_and_empty_history(self):
        raw = dict(DAY, ukn="0003", ub=DAY["ub"] + ["0013123011", "0014235902"])
        with offline(lambda req: b"\xef\xbb\xbf" + json.dumps(raw).encode()) as session:
            data = pat.read(session.get(ORIGIN))
        self.assertEqual(pat.limit_yen(data), 2500)
        self.assertEqual(pat.limit_yen({"mzj": "0" * 21}), 0)
        self.assertEqual(
            pat.history(data),
            [
                ks.PatReceipt(category="JRA", receipt_number="0012", received_at=time(8, 15)),
                ks.PatReceipt(category="WIN5", receipt_number="0013", received_at=time(12, 30)),
                ks.PatReceipt(category="海外", receipt_number="0014", received_at=time(23, 59)),
            ],
        )
        for rows in (None, []):
            self.assertEqual(pat.history({"ukn": "0000", "ub": rows}), [])

    def test_malformed_reply_is_private(self):
        for raw in (b"private", b'{"erc":"000","erc":"000"}', b"[]", b'{"erc":"private"}', b"\xff"):
            with offline(lambda req, body=raw: body) as session, self.assertRaises(ks.PatError) as error:
                pat.read(session.get(ORIGIN))
            self.assertIsNone(error.exception.__context__)
            self.assertNotIn("private", str(error.exception))
        for status in [302, 403, 503]:
            response = requests.Response()
            response.status_code = status
            with self.assertRaises(ks.PatError):
                pat.read(response)

    def test_inconsistent_summary(self):
        for rows in (None, [], ["0001"], ["0001240000"], ["0001136000"], ["0001091009"]):
            with self.assertRaises(ks.PatError):
                pat.history(dict(DAY, ub=rows))
        with self.assertRaises(ks.PatError):
            pat.history(dict(DAY, ukn="0002", ub=DAY["ub"] * 2))
        for bad in (0, LIMIT[1:], "０" * 21, LIMIT[:-2] + "60"):
            with self.assertRaises(ks.PatError):
                pat.limit_yen({"mzj": bad})

    def test_guide_requires_exactly_one_matching_race(self):
        pat.check_guide(GUIDE, RID, FRAMES, [WIN])
        for bad in ("A610212000", "A520212000", "A510112000", "A510211000"):
            with self.assertRaises(ks.PatError):
                pat.check_guide(dict(GUIDE, mg=[bad]), RID, FRAMES)
        for groups in ([], [None], [[]], [[None] * 11]):
            with self.assertRaises(ks.PatError):
                pat.check_guide(dict(GUIDE, jg=groups), RID, FRAMES)
        with self.assertRaises(ks.PatError):
            pat.check_guide(dict(GUIDE, mg=GUIDE["mg"] * 2, jg=GUIDE["jg"] * 2), RID, FRAMES)

    def test_unavailable_race_or_selection(self):
        for row in (
            "0" * 26,
            RACE[:-1],
            RACE.replace("1200", "2400"),
            RACE.replace("030", "040"),
            *(RACE[:6] + status + RACE[7:] for status in "1239"),
            RACE[:7] + "7" + RACE[8:],
            RACE[:18] + "3" + RACE[19:],
        ):
            with self.subTest(row=row), self.assertRaises(ks.PatError):
                pat.check_guide(dict(GUIDE, jg=[[row] * 11]), RID, FRAMES, [WIN])
        repeated = ks.PatBet(bet_type="bracket", numbers=(8, 8), amount_yen=100)
        full = dict(GUIDE, jg=[[RACE.replace("030", "090")] * 11])
        frames = {n: min(n, 8) for n in range(1, 10)}
        pat.check_guide(full, RID, frames, [repeated])
        with self.assertRaises(ks.PatError):
            pat.check_guide(GUIDE, RID, FRAMES, [repeated])
        with self.assertRaises(ks.PatError):
            pat.check_guide(GUIDE, RID, FRAMES, [dict(WIN, numbers=(4,))])

    def test_card(self):
        runner = "2,03," + ",".join([""] * 14)
        self.assertEqual(pat.racecard({"de": [runner]}), {3: 2})
        for rows in ([], ["2,03"], [runner] * 2, [runner.replace("03", "19")]):
            with self.assertRaises(ks.PatError):
                pat.racecard({"de": rows})

    def test_eight_regular_markets(self):
        # Independent, fixed examples include reversed selections and a repeated frame.
        cases = [
            ("win", (1,), "0180000000000000"),
            ("place", (18,), "0200004000000000"),
            ("bracket", (8, 8), "0301000040000000"),
            ("quinella", (2, 1), "0480001000000000"),
            ("wide", (1, 2), "0580001000000000"),
            ("exacta", (18, 1), "0600006000000000"),
            ("trio", (3, 1, 2), "0780001000020000"),
            ("trifecta", (18, 1, 3), "0800006000020000"),
        ]
        bets = [ks.PatBet(bet_type=kind, numbers=nums, amount_yen=1600) for kind, nums, _ in cases]
        order = ks.PatOrder(RID, bets)._claim()
        expected = [f"100{i:02X}5B1{bits}0010" for i, (_, _, bits) in enumerate(cases)]
        self.assertEqual(pat.lines(order), expected)
        pat.check_cart({"erc": "000", "nb": expected, "tot": "000000012800"}, order)
        self.assertTrue(all(len(line) == 28 for line in expected))

    def test_all_regular_selections_round_trip(self):
        runners = range(1, 19)
        count = 0
        for market, choices in (
            ("win", combinations(runners, 1)),
            ("place", combinations(runners, 1)),
            ("bracket", combinations_with_replacement(range(1, 9), 2)),
            ("quinella", combinations(runners, 2)),
            ("wide", combinations(runners, 2)),
            ("exacta", permutations(runners, 2)),
            ("trio", combinations(runners, 3)),
            ("trifecta", permutations(runners, 3)),
        ):
            bets = [ks.PatBet(bet_type=market, numbers=c, amount_yen=100) for c in choices]
            for offset in range(0, len(bets), 255):
                batch = bets[offset : offset + 255]
                order = ks.PatOrder(RID, batch)._claim()
                for i, line in enumerate(pat.lines(order)):
                    self.assertEqual(int(line[3:5], 16), i)
                    bits = f"{int(line[10:24], 16):056b}"
                    self.assertTrue(bits.endswith("00"))
                    decoded = tuple(j % 18 + 1 for j, b in enumerate(bits) if b == "1")
                    self.assertEqual(decoded, batch[i]["numbers"])
                    count += 1
        self.assertEqual(count, 6396)

    def test_no_other_transport(self):
        with offline(lambda req: b"") as session:
            for origin in (
                "http://pat.invalid/",
                "https://example.invalid/",
                "https://pat.invalid.example/",
            ):
                with self.assertRaises(requests.exceptions.InvalidSchema):
                    session.get(origin)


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


class MockPage:
    """Test-only route names. No actual login protocol, URLs, credentials or sockets."""

    login_error = "Mock login failed"

    def __init__(self, stack, respond):
        self.session = stack.enter_context(offline(respond))

    def get(self, name):
        return pat.read(self.session.get(ORIGIN + name, allow_redirects=False))

    def login(self, *_):
        self.get("start")

    def logout(self):
        self.get("close")

    def balance(self):
        return pat.limit_yen(self.get("balance"))

    def history(self):
        return pat.history(self.get("history"))

    def exchange(self, name, order, timeout=None):
        body = {"nb": pat.lines(order), "tot": str(order["total_amount_yen"]).zfill(12)}
        response = self.session.post(
            ORIGIN + name,
            json=body,
            allow_redirects=False,
            timeout=10 if timeout is None else timeout / 1000,
        )
        return pat.read(response)

    def prepare(self, order):
        pat.check_guide(
            self.get("guide"), order["race_id"], pat.racecard(self.get("card")), order["bets"]
        )
        pat.check_cart(self.exchange("cart", order), order)

    def confirm(self, order, *, timeout):
        return pat.accepted(self.exchange("confirm", order, timeout), order)


class OfflineFlowTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.expected = {"nb": [LINE], "tot": "000000000100"}
        self.responses = {
            "start": {"erc": "000"},
            "close": {"erc": "000"},
            "balance": DAY,
            "history": DAY,
            "guide": GUIDE,
            "card": CARD,
            "cart": CART,
            "confirm": ACCEPTED,
        }
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("keibascraper.jra.today", return_value=date(2025, 6, 1)))
        stack.enter_context(patch.object(ks.Client, "load"))
        stack.enter_context(patch("keibascraper.pat.PatPage", lambda s: MockPage(s, self.respond)))
        self.network = stack.enter_context(
            patch.object(
                requests.adapters.HTTPAdapter, "send", side_effect=AssertionError("Network disabled")
            )
        )
        self.addCleanup(self.network.assert_not_called)

    def respond(self, request):
        name = request.url.removeprefix(ORIGIN)
        self.events.append(name)
        if name in ("cart", "confirm"):
            self.assertEqual(request.method, "POST")
            self.assertEqual(json.loads(request.body), self.expected)
        else:
            self.assertIsNone(request.body)
        reply = self.responses[name]
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply).encode()

    def test_review_and_receipt(self):
        with client() as session:
            self.assertEqual(session.balance(), 2500)
            result = session.purchase(RID, [WIN])
            self.assertEqual(result["status"], "accepted")
            self.assertEqual(result["receipt_number"], session.history()[0]["receipt_number"])
        self.assertEqual(
            self.events, ["start", "balance", "guide", "card", "cart", "confirm", "history", "close"]
        )

    def test_refused_start_not_retried(self):
        self.responses["start"] = {"erc": "error"}
        with self.assertRaises(ks.PatError), client():
            self.fail()
        self.assertEqual(self.events, ["start"])

    def test_mixed_order(self):
        self.expected = {"nb": [LINE, "100015B107800010000200000002"], "tot": "000000000300"}
        self.responses["cart"] = dict(CART, **self.expected)
        self.responses["confirm"] = dict(ACCEPTED, sbn="00002", **self.expected)
        trio = ks.PatBet(bet_type="trio", numbers=(3, 1, 2), amount_yen=200)
        with client() as session:
            result = session.purchase(ks.PatOrder(RID, [WIN, trio]))
            self.assertEqual(result["status"], "accepted")
            self.assertEqual(result["total_amount_yen"], 300)
            self.assertEqual(self.events.count("confirm"), 1)

    def test_stop_before_confirmation(self):
        for change in (
            {"nb": []},
            {"nb": [LINE, LINE]},
            {"tot": None},
            {"tot": "000000000200"},
            *({"nb": [LINE[:i] + "F" + LINE[i + 1 :]]} for i in range(len(LINE))),
        ):
            self.events.clear()
            with self.subTest(change=change), client() as session:
                self.responses["cart"] = dict(CART, **change)
                with self.assertRaises(ks.PatError):
                    session.purchase(RID, [WIN])
                self.assertIn("cart", self.events)
                self.assertNotIn("confirm", self.events)

    def test_incomplete_receipt(self):
        for missing in ACCEPTED:
            self.responses["confirm"] = {k: v for k, v in ACCEPTED.items() if k != missing}
            with self.subTest(missing=missing), client() as session:
                self.assertEqual(session.purchase(RID, [WIN])["status"], "unknown")

    def test_uncertain_confirmation_never_retried(self):
        for change in (
            {"nb": []},
            {"erc": "999"},
            {"sbn": "00000"},
            {"tot": "000000000200"},
            {"rti": "2500"},
            {"uk": None},
            {"ss": ["error"]},
            {"ch": ["changed"]},
            None,
        ):
            self.events.clear()
            self.responses["confirm"] = (
                requests.Timeout() if change is None else dict(ACCEPTED, **change)
            )
            with self.subTest(change=change), client() as session:
                order = ks.PatOrder(RID, [WIN])
                result = session.purchase(order)
                self.assertEqual(result["status"], "unknown")
                self.assertIsNone(result["receipt_number"])
                with self.assertRaises(ks.PatError):
                    session.purchase(RID, [WIN])
                self.assertEqual(len(session.history()), 1)
            with client() as another, self.assertRaises(ks.PatError):
                another.purchase(order)
            self.assertEqual(self.events.count("confirm"), 1)
