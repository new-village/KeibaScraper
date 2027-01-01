"""Exercise the draft HTTP path with synthetic data only, including lost replies."""

import json
import unittest
from contextlib import ExitStack
from datetime import date, datetime, time, timedelta, timezone
from itertools import combinations, combinations_with_replacement, permutations
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests

import keibascraper as ks
from keibascraper import _pat_data as pat
from keibascraper._pat_http import ORIGIN, Desktop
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


def response(raw, status=200):
    item = requests.Response()
    item.status_code = status
    item._content = raw
    return item


class DataTests(unittest.TestCase):
    def test_landing_is_not_authentication(self):
        response = requests.Response()
        response.status_code = 200
        response._content = b'<input name="inetid">'
        pat.check_landing(response)
        for encoding in ("euc_jp", "cp932", "utf-8"):
            response._content = "ただいまの時間は投票受付時間外です。".encode(encoding)
            with self.assertRaisesRegex(ks.PatClosedError, "outside"):
                pat.check_landing(response)
        response.status_code = 403
        with self.assertRaisesRegex(ks.PatError, "denied") as denied:
            pat.check_landing(response)
        self.assertNotIsInstance(denied.exception, ks.PatClosedError)
        response.status_code = 200
        response._content = b""
        with self.assertRaisesRegex(ks.PatError, "Unrecognized"):
            pat.check_landing(response)

    def test_bom_categories_amount_units_and_empty_history(self):
        raw = dict(DAY, ukn="0003", ub=DAY["ub"] + ["0013123011", "0014235902"])
        data = pat.read(response(b"\xef\xbb\xbf" + json.dumps(raw).encode()))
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
            with self.assertRaises(ks.PatError) as error:
                pat.read(response(raw))
            self.assertIsNone(error.exception.__context__)
            self.assertNotIn("private", str(error.exception))
        for status in [302, 403, 503]:
            with self.assertRaises(ks.PatError):
                pat.read(response(b"", status))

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
                encoded = pat.lines(order)
                pat.check_cart(
                    dict(CART, nb=encoded, tot=str(order["total_amount_yen"]).zfill(12)), order
                )
                for i, line in enumerate(encoded):
                    self.assertEqual(int(line[3:5], 16), i)
                    bits = f"{int(line[10:24], 16):056b}"
                    self.assertTrue(bits.endswith("00"))
                    decoded = tuple(j % 18 + 1 for j, b in enumerate(bits) if b == "1")
                    self.assertEqual(decoded, batch[i]["numbers"])
                    count += 1
        self.assertEqual(count, 6396)


# Small invented pages. This tests the client-side contract, not the live server.
LANDING = b"""<script>var URL="pw_080_i.cgi";</script><form method="post"><input name="inetid"></form>"""
MEMBER = b"""
<script src="tmpl/080_test.js"></script><script>
var g080_cFrameURL="../2017/pw_890_i.cgi";
var g080_cAuthReqId="1001", g080_cFrameReqId="1002";
</script>
<input type=text name=i><input type=password name=p><input type=text name=r>
<input name=inetid type=hidden value="AAAAAAAA"><input name=uh type=hidden value="BBBBBB">
<input name=ckn type=hidden value="00000000000">
<div id="switch_area"></div>
"""
SCRIPT = b"""
cUserInfoCode = document.FORM1.i.value + document.FORM2.p.value + document.FORM3.r.value;
cPostData = "reqid="+cReqIdCode+"&inetid="+cInetIdCode+"&uh="+cOperationDateCode+"&u="+cUserInfoCode;
g080_oXMLHttpReq.open("POST", g080_cFrameURL);
g080_oXMLHttpReq.send(cPostData);
"""
MENU = b'<ui-view></ui-view><script>var cOperationDate="CCCCCC";</script>'


class HttpFlowTests(unittest.TestCase):
    """Replace only the network boundary, using actual prepared requests."""

    def setUp(self):
        self.events = []
        self.served = {
            "first": LANDING,
            "member": MEMBER,
            "script": SCRIPT,
            "1001": dict(DAY, nm="0" * 6, mli="0" * 31),
            "1002": MENU,
            "1003": {"erc": "000"},
            "3003": DAY,
            "3001": DAY,
            "1004": GUIDE,
            "4002": CARD,
        }
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch("keibascraper.jra.today", return_value=date(2025, 6, 1)))
        self.stack.enter_context(patch.object(ks.Client, "load"))
        self.stack.enter_context(
            patch.object(requests.adapters.HTTPAdapter, "send", side_effect=self.reply)
        )
        self.step = 0

    def reply(self, request, **kwargs):
        if request.url == "https://test.invalid/order":
            self.assertEqual(request.method, "POST")
            self.assertNotIn("Cookie", request.headers)
            self.orders.append((json.loads(request.body), kwargs["timeout"]))
            self.events.append("submit")
            item = self.receipt
            if isinstance(item, Exception):
                raise item
            if isinstance(item, int):
                result = response(b"", item)
                result.headers["Location"] = "https://example.invalid/"
            else:
                result = response(json.dumps(item).encode())
            result.url = request.url
            result.request = request
            return result
        self.assertTrue(request.url.startswith(ORIGIN))
        self.assertFalse(urlsplit(request.url).query)
        self.assertNotIn("Authorization", request.headers)
        self.assertTrue(kwargs["verify"])
        self.assertGreater(kwargs["timeout"], 0)
        path = urlsplit(request.url).path
        body = {key: values[0] for key, values in parse_qs(request.body or "").items()}
        if path == "/":
            name = "first"
        elif path == "/pw_080_i.cgi":
            name = "member"
            self.assertEqual(body, {"inetid": "X" * 8})
        elif path == "/tmpl/080_test.js":
            name = "script"
        else:
            self.assertEqual(path, "/2017/pw_890_i.cgi")
            name = body["reqid"]
            if name == "1001":
                self.step = 0
                self.assertEqual(body["u"], "5" + "0" * 12 + "1" * 3)
            else:
                self.assertEqual(body["u"], str(self.step).zfill(12))
            self.assertEqual(body["inetid"], "A" * 8)
            self.assertEqual(body["uh"], ("B" if name in ("1001", "1002") else "C") * 6)
            if name == "1002":
                self.assertEqual(body["ckn"], "0" * 11)
                self.assertEqual(body["mli"], "0" * 31)
                self.assertEqual(body["fidf"], "1")
            if name not in ("1001", "1002"):
                self.assertIn("application/json", request.headers["Content-Type"])
                self.assertEqual("nm" in body, name in ("1003", "1004"))
            if name == "3001":
                self.assertEqual(body["reqk"], "1")
            if name == "4002":
                self.assertEqual(body["tr"], "A11")
        self.assertEqual(request.method, "GET" if name in ("first", "script") else "POST")
        self.events.append(name)
        item = self.served[name]
        if isinstance(item, Exception):
            raise item
        if isinstance(item, dict):
            self.step += 1
            item = json.dumps(dict(item, u=str(self.step).zfill(12))).encode()
        if type(item) is int:
            result = response(b"", item)
            result.headers["Location"] = "https://example.invalid/"
        else:
            result = response(item)
        result.url = request.url
        result.request = request
        return result

    def test_trusted_certificates_without_netrc(self):
        with patch.dict("os.environ", REQUESTS_CA_BUNDLE="service.pem"), ExitStack() as stack:
            http = Desktop(stack).http
            self.assertFalse(http.trust_env)
            self.assertEqual(http.verify, "service.pem")

    def test_account_reads_and_clear(self):
        with client() as pat_client:
            connection = pat_client._active()
            connection.http.cookies.set("example", "synthetic")
            self.assertEqual(pat_client.balance(), 2500)
            self.assertEqual(pat_client.history()[0]["receipt_number"], "0012")
            self.assertIsNone(pat_client._credentials)
            with self.assertRaises(ks.PatError):
                connection.query("unrecognized")
            with self.assertRaisesRegex(ks.PatError, "disabled"):
                pat_client.purchase(RID, [WIN])
        self.assertEqual(
            self.events, ["first", "member", "script", "1001", "1002", "1003", "3003", "3003", "3001"]
        )
        self.assertFalse(connection._state)
        self.assertFalse(connection.http.cookies)
        with self.assertRaises(ks.PatError):
            connection.confirm(ks.PatOrder(RID, [WIN])._claim(), timeout=None)

    def test_empty_navigation_placeholders_do_not_mask_member_values(self):
        self.served["member"] = (
            b'<input type="hidden" name="inetid"><input type="hidden" name="uh">' + MEMBER
        )
        with client() as session:
            self.assertEqual(session.balance(), 2500)

    def test_closed_notice_wins_over_login_link_and_preserves_no_credentials(self):
        notice = "ただいまの時間は投票受付時間外です。".encode("euc_jp")
        self.served["first"] = b"<div>" + notice + b"</div>" + LANDING
        obj = client()
        with self.assertRaisesRegex(ks.PatClosedError, "outside betting hours") as caught, obj:
            self.fail("No login when closed")
        self.assertIsInstance(caught.exception, ks.PatError)
        self.assertIsNone(caught.exception.__context__)
        self.assertEqual(self.events, ["first"])
        self.assertIsNone(obj._credentials)

    def test_closed_after_landing_or_during_account_query(self):
        notice = "<html>ただいまの時間は投票受付時間外です。</html>".encode("euc_jp")
        for stage in ("member", "1001", "1002", "3003", "3001"):
            body = "投票受付時間外".encode("utf-8-sig") if stage == "3001" else notice
            with self.subTest(stage=stage), patch.dict(self.served, {stage: body}):
                self.events.clear()
                with self.assertRaises(ks.PatError) as caught, client() as session:
                    session.history()
                self.assertIsInstance(caught.exception, ks.PatClosedError)
                self.assertIsNone(caught.exception.__context__)
                self.assertEqual(self.events[-1], stage)
                self.assertEqual(self.events.count(stage), 1)

    def test_json_instructions_are_not_a_closed_notice(self):
        self.served["3001"] = json.dumps(
            dict(DAY, u="A" * 12, note="投票受付時間外のご案内"), ensure_ascii=False
        ).encode()
        with client() as session:
            self.assertEqual(len(session.history()), 1)

    def test_auth_stops_at_unknown_or_failed_stage(self):
        for name, replacement in (
            ("first", 403),
            ("first", 302),
            ("first", LANDING.replace(b"post", b"get")),
            ("member", MEMBER.replace(b"../2017/", b"https://other.invalid/")),
            ("member", MEMBER.replace(b"password", b"text")),
            ("member", MEMBER.replace(b"</div>", b"re-entry</div>")),
            ("member", MEMBER + b'<div id="contract_area">agree</div>'),
            ("member", MEMBER.replace(b"tmpl/", b"https://other.invalid/")),
            ("member", MEMBER.replace(b"BBBBBB", b"")),
            ("script", b"ReqModernFrame();return;" + SCRIPT),
            ("script", SCRIPT.replace(b"FORM2", b"UNKNOWN")),
            ("1001", requests.Timeout("private")),
            ("1001", {"erc": "035"}),
            ("1001", {"erc": "000"}),
            ("1001", 307),
            ("1002", b"<h1>notice</h1>"),
            ("1003", b"{}"),
            ("3003", {"erc": "000"}),
        ):
            with self.subTest(name=name), patch.dict(self.served, {name: replacement}):
                self.events.clear()
                with self.assertRaises(ks.PatError) as e, client():
                    self.fail("Login must stop")
                self.assertNotIsInstance(e.exception, ks.PatClosedError)
                self.assertIsNone(e.exception.__context__)
                self.assertNotIn("private", str(e.exception))
                self.assertEqual(self.events[-1], name)
                self.assertEqual(self.events.count(name), 1)

    def test_session_token_not_reused_after_network_error(self):
        with client() as session:
            self.served["3001"] = requests.Timeout("secret")
            for _ in range(2):
                with self.assertRaises(ks.PatError):
                    session.history()
            self.assertEqual(self.events.count("3001"), 1)

    def simulate(self):
        reply = self.reply

        class Adapter(requests.adapters.BaseAdapter):
            def send(self, request, **kwargs):
                return reply(request, **kwargs)

            def close(self):
                pass

        class Simulated(Desktop):
            order_url = "https://test.invalid/order"

            def __init__(self, stack):
                super().__init__(stack)
                self.http.mount(self.order_url, Adapter())

        self.stack.enter_context(patch("keibascraper.pat.Desktop", Simulated))
        self.orders = []
        self.receipt = ACCEPTED

    def test_simulation_never_falls_back_to_the_network(self):
        self.simulate()
        with client() as session:
            page = session._active()
            del page.http.adapters[page.order_url]
            with self.assertRaisesRegex(ks.PatError, "disabled"):
                session.purchase(RID, [WIN])
            page.http.mount(page.order_url, requests.adapters.HTTPAdapter())
            with self.assertRaisesRegex(ks.PatError, "disabled"):
                session.purchase(RID, [WIN])
        self.assertNotIn("1004", self.events)
        self.assertEqual(self.orders, [])

    def test_full_review_and_receipt(self):
        self.simulate()
        now = datetime.now(timezone.utc)
        with client() as session, patch("keibascraper.pat._now", return_value=now):
            result = session.purchase(RID, [WIN], confirm_before=now + timedelta(milliseconds=300))
            self.assertEqual(result["status"], "accepted")
            self.assertEqual(result["receipt_number"], session.history()[0]["receipt_number"])
            with self.assertRaises(ks.PatError):
                session._active().confirm(result, timeout=None)
        self.assertEqual(self.orders, [({"race_id": RID, "nb": [LINE], "tot": "000000000100"}, 0.3)])
        self.assertEqual(self.events[-4:], ["1004", "4002", "submit", "3001"])

    def test_mixed_order(self):
        self.simulate()
        rows = [LINE, "100015B107800010000200000002"]
        self.receipt = dict(ACCEPTED, nb=rows, tot="000000000300", sbn="00002")
        trio = ks.PatBet(bet_type="trio", numbers=(3, 1, 2), amount_yen=200)
        with client() as session:
            result = session.purchase(ks.PatOrder(RID, [WIN, trio]))
            self.assertEqual(result["status"], "accepted")
            self.assertEqual(result["total_amount_yen"], 300)
        self.assertEqual(self.orders, [({"race_id": RID, "nb": rows, "tot": "000000000300"}, 10)])

    def test_mismatch_never_confirmed(self):
        self.simulate()
        original = requests.Session.prepare_request

        def corrupt(http, draft):
            request = original(http, draft)
            if draft.url == "https://test.invalid/order":
                payload = json.loads(request.body)
                request.body = (
                    change if isinstance(change, bytes) else json.dumps(dict(payload, **change)).encode()
                )
                checked.append(request)
            return request

        for change in (
            b"invalid",
            b'{"tot":"100","tot":"100"}',
            {"unexpected": 0},
            {"race_id": "2025052505021211"},
            {"nb": []},
            {"nb": [LINE, LINE]},
            {"tot": None},
            {"tot": "000000000200"},
            *({"nb": [LINE[:i] + "F" + LINE[i + 1 :]]} for i in range(len(LINE))),
        ):
            checked = []
            with (
                self.subTest(change=change),
                client() as session,
                patch.object(requests.Session, "prepare_request", corrupt),
            ):
                with self.assertRaises(ks.PatError):
                    session.purchase(RID, [WIN])
                self.assertEqual(len(checked), 1)
                self.assertFalse(self.orders)

    def test_full_rejection_requires_all_matching_rows(self):
        self.simulate()
        for flag in "23A":
            self.receipt = dict(
                ACCEPTED, nb=[flag + LINE[1:]], tot="0" * 12, sbn="00000", uk=None, rti=None
            )
            with client() as session:
                result = session.purchase(RID, [WIN])
                self.assertEqual(result["status"], "rejected")
                self.assertIsNone(result["receipt_number"])
                with self.assertRaises(ks.PatError):
                    session.purchase(RID, [WIN])
        self.assertEqual(len(self.orders), 3)

    def test_partial_rejection_is_unknown(self):
        self.simulate()
        second = "100015B107800010000200000002"
        self.receipt = dict(
            ACCEPTED, nb=[LINE, "2" + second[1:]], tot="0" * 12, sbn="00000", uk=None, rti=None
        )
        trio = ks.PatBet(bet_type="trio", numbers=(3, 1, 2), amount_yen=200)
        with client() as session:
            self.assertEqual(session.purchase(RID, [WIN, trio])["status"], "unknown")
            with self.assertRaises(ks.PatError):
                session.purchase(RID, [WIN, trio])
        self.assertEqual(len(self.orders), 1)

    def test_uncertain_confirmation_never_retried(self):
        self.simulate()
        for raw in (
            *({k: v for k, v in ACCEPTED.items() if k != missing} for missing in ACCEPTED),
            *(
                dict(ACCEPTED, **change)
                for change in (
                    {"nb": []},
                    {"erc": "999"},
                    {"sbn": "00000"},
                    {"tot": "000000000200"},
                    {"rti": "2500"},
                    {"uk": None},
                    {"uk": "0000"},
                    {"ss": ["error"]},
                    {"ch": ["changed"]},
                    {
                        "nb": ["2" + LINE[1:-1] + "2"],
                        "tot": "0" * 12,
                        "sbn": "00000",
                        "uk": None,
                        "rti": None,
                    },
                    {"nb": ["8" + LINE[1:]]},
                )
            ),
            requests.Timeout(),
            307,
            503,
            None,
            False,
        ):
            self.orders.clear()
            self.receipt = raw
            with self.subTest(reply=raw), client() as session:
                order = ks.PatOrder(RID, [WIN])
                result = session.purchase(order)
                self.assertEqual(result["status"], "unknown")
                self.assertIsNone(result["receipt_number"])
                with self.assertRaises(ks.PatError):
                    session.purchase(RID, [WIN])
                self.assertEqual(len(session.history()), 1)
            with client() as another, self.assertRaises(ks.PatError):
                another.purchase(order)
            self.assertEqual(len(self.orders), 1)
