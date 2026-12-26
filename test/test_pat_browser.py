"""Exercise real browser controls on a synthetic, offline origin."""

import asyncio
import shutil
import unittest
from datetime import date, datetime, time, timedelta, timezone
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
        self.routes = {}
        launch = BrowserType.launch
        original = ui._browser

        def offline(stack):
            page = original(stack)
            page.context.set_offline(True)

            def respond(route):
                path = route.request.url.removeprefix("https://pat.invalid/")
                if not path:
                    body = self.screen
                elif path in self.routes:
                    self.events.append((route.request.method, route.request.resource_type, path))
                    body = self.routes[path]
                else:
                    route.abort()
                    return
                route.fulfill(body=body, content_type="text/html; charset=utf-8")

            page.route("**/*", respond)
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

    def _staged_login(self, *, before_check=""):
        # Check the synthetic values at click time, independent of the client's
        # own checks. Only empty forms are submitted, even on the offline origin.
        self.screen = """<input name="saveCookie" type="checkbox" checked>
            <input name="inetid" type="text" maxlength="12"><form method="post" action="/member"></form>
            <a title="ログイン" href="#" onclick="
                const fields = document.getElementsByTagName('input');
                if (fields.saveCookie.checked || fields.inetid.value !== 'X'.repeat(8)) return false;
                document.forms[0].submit(); return false">Login</a>"""
        self.routes["member"] = """
            <input name="saveCookie" type="checkbox" checked>
            <input name="i" type="text" maxlength="8">
            <input name="p" type="password" maxlength="4">
            <input name="r" type="text" maxlength="4">
            <form method="post" action="/menu"></form>
            <a href="#" title="ネット投票メニューへ" onclick="
                const fields = document.getElementsByTagName('input');
                if (fields.saveCookie.checked || fields.i.value !== '5' + '0'.repeat(7) ||
                    fields.p.value !== '0'.repeat(4) || fields.r.value !== '0' + '1'.repeat(3))
                    return false;
                BEFORE_CHECK
                fetch('/check', {method: 'POST'}).then(() => document.forms[0].submit());
                return false;">Next</a>""".replace("BEFORE_CHECK", before_check)
        self.routes["check"] = "ok"
        self.routes["data"] = "ok"

    def test_desktop_browser_settings(self):
        self._staged_login()
        self.screen += """<script>
            document.cookie = 'probe=ok; Secure; SameSite=Lax; Path=/';
            </script>"""
        self.routes["menu"] = fixture("pat")
        with client():
            size = self.page.viewport_size
            self.assertGreaterEqual(size["width"], 1024)
            self.assertGreaterEqual(size["height"], 768)
            self.assertTrue(self.page.evaluate("document.cookie.includes('probe=ok')"))

    def test_cookies_disabled_stops_before_login(self):
        self._staged_login()
        self.screen += """<script>
            Object.defineProperty(navigator, 'cookieEnabled', {value: false});
            </script>"""
        with self.assertRaisesRegex(ks.PatError, "cookies"), client():
            self.fail("Cookies disabled")
        self.assertEqual(self.events, [])
        self.assertTrue(self.page.is_closed())

    def test_login_requires_menu_after_navigation(self):
        # All responses are HTTP 200, including the page without a menu.
        self._staged_login()
        self.routes["menu"] = """<script>fetch('/data', {method:'POST'})</script>"""
        with self.assertRaisesRegex(ks.PatError, "menu could not be verified"), client():
            self.fail("HTTP status alone must not establish a session")
        self.assertEqual(
            self.events,
            [
                ("POST", "document", "member"),
                ("POST", "fetch", "check"),
                ("POST", "document", "menu"),
                ("POST", "fetch", "data"),
            ],
        )
        self.assertTrue(self.page.is_closed())

    def test_login_without_navigation(self):
        self._staged_login()
        self.routes["member"] = self.routes["member"].replace("document.forms[0].submit()", "void 0")
        with self.assertRaisesRegex(ks.PatError, "did not reach a new page"), client():
            self.fail("Missing navigation")
        self.assertEqual(self.events, [("POST", "document", "member"), ("POST", "fetch", "check")])

    def test_member_button_not_clickable(self):
        self._staged_login()
        self.routes["member"] = self.routes["member"].replace(">Next</a>", "></a>")
        with self.assertRaisesRegex(ks.PatError, "member form submission"), client():
            self.fail("An empty, unstyled menu link is not a successful click")
        self.assertEqual(self.events, [("POST", "document", "member")])
        self.assertTrue(self.page.is_closed())

    def test_login_after_async_menu_load(self):
        self._staged_login()
        self.routes["menu"] = """<script>
            fetch('/data', {method:'POST'}).then(r => r.text()).then(s => document.body.innerHTML=s)
            </script>"""
        self.routes["data"] = fixture("pat")
        with client() as pat:
            self.assertEqual(pat.balance(), 12300)
        self.assertEqual(self.events.count(("POST", "document", "menu")), 1)
        self.assertEqual(self.events.count(("POST", "fetch", "data")), 1)
        self.assertEqual(self.events[-1], "logout")

    def test_login_waits_for_formatted_limit_after_button(self):
        self._staged_login()
        # The live menu button can appear before the amount is ready. Use a
        # synthetic partial amount to ensure a digit alone cannot end the wait.
        self.routes["menu"] = (
            fixture("pat").replace("12,300円", '<span id="limit">12,300</span>')
            + """<script>
            setTimeout(() => document.getElementById('limit').append('円'), 300)
            </script>"""
        )
        with client() as pat:
            self.assertEqual(pat.balance(), 12300)
        self.assertEqual(self.events.count(("POST", "fetch", "check")), 1)
        self.assertEqual(self.events.count(("POST", "document", "menu")), 1)
        self.assertEqual(self.events[-1], "logout")

    def test_login_notice_after_partial_menu(self):
        self._staged_login()
        # The demo can show the menu shell, then a notice, then the usable menu.
        self.routes["menu"] = """<table><tr><td>購入限度額</td><td>0円</td></tr></table>
            <section hidden><h1>重要なお知らせ</h1>
              <button class="btn-ok" ui-sref="home" onclick="
                recordEvent('notice');
                fetch('/data').then(r => r.text()).then(s => document.body.innerHTML=s)
              ">OK</button>
            </section>
            <script>setTimeout(() => document.querySelector('section').hidden = false, 200)</script>"""
        self.routes["data"] = fixture("pat")
        with client() as pat:
            self.assertEqual(pat.balance(), 12300)
        self.assertEqual(self.events.count("notice"), 1)
        self.assertEqual(self.events.count(("POST", "fetch", "check")), 1)
        self.assertEqual(self.events[-1], "logout")

    def test_member_alert_is_not_a_navigation_timeout(self):
        # The PC demo reports invalid fields in a native alert, outside the DOM.
        self._staged_login(
            before_check=r"""alert('加入者番号、暗証番号、P-ARS番号に誤りがあります。\n再度入力し直してください。'
                    + fields.p.value + 'private detail'); return false;""",
        )
        with (
            self.assertRaisesRegex(ks.PatError, "re-entry.*browser alert on the member form") as caught,
            client(),
        ):
            self.fail("A native validation alert must stop login")
        self.assertIsNone(caught.exception.__context__)
        self.assertNotIn("private detail", str(caught.exception))
        self.assertNotIn("0" * 4, str(caught.exception))
        self.assertEqual(self.events, [("POST", "document", "member")])
        self.assertTrue(self.page.is_closed())

    def test_browser_alert_at_inet_id_step(self):
        self._staged_login()
        self.screen = self.screen.replace("document.forms[0].submit()", "alert('再入力してください。')")
        with (
            self.assertRaisesRegex(ks.PatError, "re-entry.*browser alert at the INET-ID step"),
            client(),
        ):
            self.fail("A first-step alert must not allow entry into the member form")
        self.assertEqual(self.events, [])
        self.assertTrue(self.page.is_closed())

    def test_member_alert_after_background_response(self):
        self._staged_login()
        self.routes["member"] = self.routes["member"].replace(
            "document.forms[0].submit()", "alert('再度入力してください。')"
        )
        with (
            self.assertRaisesRegex(
                ks.PatError, "re-entry.*browser alert after a background POST response"
            ),
            client(),
        ):
            self.fail("Unexpected login")
        self.assertEqual(self.events, [("POST", "document", "member"), ("POST", "fetch", "check")])
        self.assertTrue(self.page.is_closed())

    def test_login_does_not_accept_or_ignore_a_dialog(self):
        self._staged_login()
        self.routes["member"] = self.routes["member"].replace(
            "document.forms[0].submit()",
            """{ if (confirm('private detail')) recordEvent('agree'); document.forms[0].submit() }""",
        )
        self.routes["menu"] = fixture("pat")
        with self.assertRaisesRegex(ks.PatError, "browser dialog") as caught, client():
            self.fail("A menu after an unexpected prompt must not establish a session")
        self.assertNotIn("private detail", str(caught.exception))
        self.assertNotIn("agree", self.events)
        self.assertEqual(self.events.count(("POST", "fetch", "check")), 1)
        self.assertTrue(self.page.is_closed())

    def _member_message(self, area, action):
        self._staged_login()
        self.routes["member"] = (
            self.routes["member"].replace(
                "document.forms[0].submit()", "document.querySelector('section').hidden = false"
            )
            + f"""
            <section id="{area}" hidden>
              <input type="button" value=" Ｏ　Ｋ " onclick="JavaScript:{action}();return false;">
            </section>
            <script>
              function ReqModernFrame() {{ document.forms[0].submit() }}
              function SwitchPreviousPage() {{ recordEvent('retry') }}
              function AgreeContract() {{ recordEvent('agree') }}
            </script>"""
        )
        self.routes["menu"] = fixture("pat")

    def test_login_maps_distinct_fields_before_inline_rejection(self):
        self._member_message("switch_area", "SwitchPreviousPage")
        self.routes["member"] += """<script>
            document.querySelector('section').prepend('入力に誤りがあります。再度入力してください。');
            </script>"""
        with (
            self.assertRaisesRegex(ks.PatError, "re-entry.*page text after a background POST response"),
            client(),
        ):
            self.fail("An inline rejection must end the session")
        self.assertEqual(self.events, [("POST", "document", "member"), ("POST", "fetch", "check")])
        self.assertTrue(self.page.is_closed())

    def test_member_check_http_200_can_require_reentry(self):
        # Synthetic PC flow. The validation POST contains no fields and the
        # visible message identifies the group, never an individual bad value.
        self._staged_login(
            before_check="""const check = new XMLHttpRequest();
                check.open('POST', '/check');
                check.onload = () => {
                    const message = document.querySelector('section');
                    message.prepend(check.responseText);
                    message.hidden = false;
                };
                check.send(); return false;""",
        )
        self.routes["member"] += """<section id="switch_area" hidden>
            <input type="button" value="OK" onclick="JavaScript:SwitchPreviousPage();return false;">
            </section><script>function SwitchPreviousPage() {recordEvent('retry')}</script>"""
        self.routes["check"] = (
            "加入者番号、暗証番号、Ｐ－ＡＲＳ番号に誤りがあります。再度入力してください。private detail"
        )
        with (
            self.assertRaisesRegex(ks.PatError, "re-entry of member details.*background") as caught,
            client(),
        ):
            self.fail("An HTTP 200 member check is not proof of login")
        self.assertNotIn("private detail", str(caught.exception))
        self.assertIsNone(caught.exception.__context__)
        self.assertEqual(self.events, [("POST", "document", "member"), ("POST", "xhr", "check")])
        self.assertTrue(self.page.is_closed())

    def test_background_get_is_not_a_member_submission(self):
        self._member_message("switch_area", "SwitchPreviousPage")
        self.routes["member"] = (
            self.routes["member"].replace("fetch('/check', {method: 'POST'})", "fetch('/data')")
            + """<script>document.querySelector('section').prepend('再度入力してください。')</script>"""
        )
        with self.assertRaisesRegex(ks.PatError, "re-entry in page text on the member form"), client():
            self.fail("Loading unrelated data cannot establish a login response")
        self.assertEqual(self.events, [("POST", "document", "member"), ("GET", "fetch", "data")])

    def test_login_continues_only_to_menu(self):
        self._member_message("switch_area", "ReqModernFrame")
        with client() as pat:
            self.assertEqual(pat.balance(), 12300)
        self.assertEqual(self.events.count(("POST", "document", "menu")), 1)
        self.assertEqual(self.events.count(("POST", "fetch", "check")), 1)

    def test_rejection_after_forward_is_not_a_missing_menu(self):
        self._member_message("switch_area", "ReqModernFrame")
        self.routes["menu"] = "<p>入力に誤りがあります。再度入力してください。</p>"
        with self.assertRaisesRegex(ks.PatError, "re-entry.*page text after navigation"), client():
            self.fail("A subsequent rejection must stop login")
        self.assertEqual(self.events.count(("POST", "fetch", "check")), 1)
        self.assertEqual(self.events.count(("POST", "document", "menu")), 1)
        self.assertTrue(self.page.is_closed())

    def test_unrecognized_notice_is_not_acknowledged(self):
        self._staged_login()
        self.routes["menu"] = """<h1>内容に同意してください</h1>
            <button class="btn-ok" ui-sref="home" onclick="recordEvent('agree')">OK</button>"""
        with self.assertRaises(ks.PatError), client():
            self.fail("Only the known notice can be acknowledged")
        self.assertNotIn("agree", self.events)
        self.assertTrue(self.page.is_closed())

    def test_login_never_retries_or_agrees(self):
        for area, action, reason in [
            ("switch_area", "SwitchPreviousPage", "message requiring review"),
            ("contract_area", "AgreeContract", "agreement"),
        ]:
            self.events.clear()
            self._member_message(area, action)
            with self.subTest(action=action), self.assertRaisesRegex(ks.PatError, reason), client():
                self.fail("Unexpected login")
            self.assertEqual(self.events, [("POST", "document", "member"), ("POST", "fetch", "check")])

    def test_login_checks_fields_after_focus_leaves(self):
        self.screen = self.screen.replace('name="r"', """name="r" onchange="this.value=''" """).replace(
            'title="ネット投票メニューへ"',
            """title="ネット投票メニューへ" onclick="recordEvent('login')" """,
        )
        with self.assertRaisesRegex(ks.PatError, "member form"), client():
            self.fail("A field was cleared by the form's change handler")
        self.assertEqual(self.events, [])
        self.assertTrue(self.page.is_closed())

    def test_authentication_stops_on_rejection(self):
        self.screen = self.screen.replace(
            'title="ネット投票メニューへ"',
            """title="ネット投票メニューへ" onclick="recordEvent('login');
                document.body.innerText='入力に誤りがあります。再度入力してください。'" """,
        )
        with self.assertRaisesRegex(ks.PatError, "re-entry") as caught, client():
            self.fail("Unexpected login")
        self.assertEqual(self.events, ["login"])
        self.assertIsNone(caught.exception.__context__)
        self.assertTrue(self.page.is_closed())

    def test_notebook_order_and_repeated_cell(self):
        # Jupyter runs user code on an active asyncio loop.
        order = ks.PatOrder(RID, [WIN])

        async def run():
            with client() as pat:
                self.assertEqual(pat.balance(), 12300)
                self.assertEqual(pat.history()[0]["receipt_number"], "0003")
                receipt = pat.purchase(order)
                self.assertEqual(receipt["status"], "accepted")
            with client() as pat, self.assertRaisesRegex(ks.PatError, "already been used"):
                pat.purchase(order)

        asyncio.run(run())
        self.assertEqual(self.events, ["review", "submit", "logout", "logout"])

    def test_expired_in_dialog_never_clicks_or_reuses_cart(self):
        start = datetime.now(timezone.utc)
        end = start + timedelta(seconds=1)
        with client() as pat, patch("keibascraper.pat._now", side_effect=[start, start, end]):
            with self.assertRaisesRegex(ks.PatError, "deadline"):
                pat.purchase(ks.PatOrder(RID, [WIN]), confirm_before=end)
            with self.assertRaises(ks.PatError):
                pat.purchase(RID, [WIN])
            with self.assertRaises(ks.PatError):
                pat.deposit(100)
        self.assertEqual(self.events, ["review", "logout"])

    def test_entry_to_receipt(self):
        with client() as pat:
            self.assertFalse(self.page.locator('[name="saveCookie"]').is_checked())
            self.assertEqual(pat.balance(), 12300)
            bets = [
                WIN,
                ks.PatBet(bet_type="exacta", numbers=(6, 3), amount_yen=300),
                ks.PatBet(bet_type="bracket", numbers=(4, 4), amount_yen=100),
            ]
            purchase = pat.purchase(
                RID, bets, confirm_before=datetime.now(timezone.utc) + timedelta(minutes=1)
            )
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

    def test_changed_receipt_details_block_resubmission(self):
        with client() as pat:
            self.page.evaluate("""() => {const send = accept;
                accept = () => {send(); result.querySelector('.vote-content + td').innerText = '13'} }""")
            result = pat.purchase(RID, [WIN])
            self.assertEqual(result["status"], "unknown")
            self.assertIsNone(result["receipt_number"])
            with self.assertRaises(ks.PatError):
                pat.purchase(RID, [WIN])
            with self.assertRaises(ks.PatError):
                pat.deposit(100)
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
