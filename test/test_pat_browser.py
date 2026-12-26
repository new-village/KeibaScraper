"""Exercise real browser controls on a synthetic, offline origin."""

import shutil
import unittest
from datetime import date, time
from importlib.util import find_spec
from unittest.mock import patch

import keibascraper as ks
from keibascraper import _pat_browser as ui
from test.test_pat import WIN, client
from test.test_records import RID, fixture

CHROME = shutil.which("chromium") or shutil.which("google-chrome")


@unittest.skipUnless(find_spec("playwright") and CHROME, "requires Playwright and Chromium or Chrome")
class BrowserTests(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import BrowserType

        self.events = []
        self.screen = fixture("pat")
        launch = BrowserType.launch
        original = ui._browser

        def offline(stack):
            page = original(stack)
            page.context.set_offline(True)
            page.route("**/*", lambda r: r.fulfill(body=self.screen, content_type="text/html"))
            page.context.set_default_timeout(2000)
            page.context.route(
                "https://pat.invalid/deposit",
                lambda r: r.fulfill(body=fixture("pat_deposit"), content_type="text/html"),
            )
            page.context.expose_function("recordEvent", self.events.append)
            page.set_default_timeout(1500)
            self.page = page
            return page

        for mock in [
            patch.object(ui, "_URL", "https://pat.invalid/"),
            patch.object(ui, "_browser", offline),
            patch.object(BrowserType, "launch", lambda driver: launch(driver, executable_path=CHROME)),
            patch.object(ui.jra, "today", return_value=date(2026, 12, 13)),
            patch.object(ks.Client, "_request", return_value=fixture("entry")),
        ]:
            mock.start()
            self.addCleanup(mock.stop)

    def test_authentication_stops_on_rejection(self):
        self.screen = self.screen.replace(
            'title="ネット投票メニューへ"',
            """title="ネット投票メニューへ" onclick="recordEvent('login');
                document.body.innerText='入力に誤りがあります。再度入力してください。'" """,
        )
        with self.assertRaises(ks.PatError) as caught, client():
            self.fail("Unexpected login")
        self.assertEqual(self.events, ["login"])
        self.assertIsNone(caught.exception.__context__)
        self.assertTrue(self.page.is_closed())

    def test_entry_to_receipt(self):
        with client() as pat:
            self.assertFalse(self.page.locator('[name="saveCookie"]').is_checked())
            self.assertEqual(pat.balance(), 12300)
            bets = [
                WIN,
                ks.PatBet(bet_type="exacta", numbers=(6, 3), amount_yen=300),
                ks.PatBet(bet_type="bracket", numbers=(4, 4), amount_yen=100),
            ]
            purchase = pat.purchase(RID, bets)
            self.assertEqual(purchase["status"], "accepted")
            self.assertEqual(purchase["receipt_number"], "0004")
            self.assertEqual(purchase["total_amount_yen"], 500)
            self.assertEqual(
                pat.history(),
                [ks.PatReceipt(category="通常", receipt_number="0003", received_at=time(9, 48))],
            )
        self.assertTrue(self.page.is_closed())
        self.assertEqual(self.events, ["review", "submit", "logout"])

    def test_cart_mismatches(self):
        with client() as pat:
            page = self.page
            cart = page.locator("bet-list-cart")
            order = ks.PatPurchase(
                race_id=RID, bets=[WIN], total_amount_yen=100, status="unknown", receipt_number=None
            )
            page.evaluate("orders.push(['単勝', '3', 1])")
            for change in [
                "cart.querySelector('.vote-content').innerText = '阪神（日）11R単勝締切時刻：09:58'",
                "cart.querySelector('.vote-content').innerText = '中山（日）1R単勝締切時刻：09:58'",
                "cart.querySelector('.vote-content').innerText = '阪神（日）1R複勝締切時刻：09:58'",
                "cart.querySelector('.vote-content + td').innerText = '13'",
                "cart.querySelector('.amount input').value = '2'",
                "cart.querySelector('.number').innerText = '200'",
                "cart.querySelector('[ng-model]').value = '200'",
                "cart.querySelector('tr').remove()",
                "cart.querySelector('tbody').append(cart.querySelector('tr').cloneNode(true))",
            ]:
                page.evaluate("review(); cart.querySelector('[ng-model]').value = '100'")
                ui._verify(cart, order, result=False)
                page.evaluate(change)
                with self.subTest(change=change), self.assertRaises(ValueError):
                    ui._verify(cart, order, result=False)
            page.evaluate("() => { orders.length = 0; review = () => {orders[0][2] = 2; render(cart)} }")
            with self.assertRaises(ks.PatError):
                pat.purchase(RID, [WIN])
        self.assertEqual(self.events, ["logout"])

    def test_change_in_confirmation_dialog_stops_submission(self):
        with client() as pat:
            self.page.evaluate("""() => {const openDialog = ask;
                ask = () => {openDialog(); cart.querySelector('.amount input').value = '2'} }""")
            with self.assertRaises(ks.PatError):
                pat.purchase(RID, [WIN])
        self.assertEqual(self.events, ["review", "logout"])

    def test_unverified_receipt_is_unknown(self):
        with client() as pat:
            self.page.evaluate("""() => {const send = accept;
                accept = () => {send(); result.querySelector('.heading-line').innerText = '受付番号：'} }""")
            self.assertEqual(pat.purchase(RID, [WIN])["status"], "unknown")
            with self.assertRaises(ks.PatError):
                pat.purchase(RID, [WIN])
        self.assertEqual(self.events, ["review", "submit", "logout"])

    def test_explicit_rejection(self):
        with client() as pat:
            self.page.evaluate("""() => {
                accept = () => {
                    recordEvent('submit');
                    promptBox.querySelector('p').innerText = '投票内容はすべて受け付けられませんでした。'
                }
            }""")
            result = pat.purchase(RID, [WIN])
            self.assertEqual(result["status"], "rejected")
            self.assertIsNone(result["receipt_number"])
            with self.assertRaises(ks.PatError):
                pat.purchase(RID, [WIN])
        self.assertEqual(self.events, ["review", "submit", "logout"])

    def test_free_deposits(self):
        with client() as pat:
            first = pat.deposit(1000)
            self.assertEqual(
                first,
                ks.PatDeposit(
                    amount_yen=1000, status="accepted", receipt_id="000000001", deposit_number=1
                ),
            )
            self.page.evaluate("window.count = 2")
            self.assertEqual(pat.deposit(1000)["deposit_number"], 2)
            with self.assertRaises(ks.PatError):
                pat.deposit(1000)
            self.assertEqual(self.page.context.pages, [self.page])
            page = pat._page
        self.assertFalse(page._pin)
        self.assertEqual(self.events, ["next", "execute", "refresh"] * 2 + ["logout"])

    def test_deposit_preflight(self):
        for mode in ("third", "fee", "changed", "late", "invalidPIN", "total"):
            self.events.clear()
            with self.subTest(mode=mode), client() as pat:
                self.page.evaluate("m => window.mode = m", mode)
                with self.assertRaises(ks.PatError):
                    pat.deposit(1000)
                self.assertEqual(self.page.context.pages, [self.page])
                self.assertEqual(self.events, [] if mode == "third" else ["next"])

    def test_unverified_deposit_receipt(self):
        for mode in ("badReceipt", "badAmount", "disconnect"):
            self.events.clear()
            with self.subTest(mode=mode), client() as pat:
                self.page.evaluate("m => window.mode = m", mode)
                result = pat.deposit(1000)
                self.assertEqual(result["status"], "unknown")
                self.assertIsNone(result["receipt_id"])
                with self.assertRaises(ks.PatError):
                    pat.deposit(1000)
                with self.assertRaises(ks.PatError):
                    pat.purchase(RID, [WIN])
                self.assertEqual(self.events, ["next", "execute"])
