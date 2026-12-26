"""Desktop PAT UI. Keep the optional browser and its cookies separate from JRADB."""

from __future__ import annotations

import os
import re
import unicodedata
from contextlib import ExitStack, suppress
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from . import jra
from .records import BetType, PatBet, PatDeposit, PatPurchase, PatReceipt

if TYPE_CHECKING:
    from playwright.sync_api import Dialog, Locator, Page, Response

_URL = "https://www.ipat.jra.go.jp/"
_MARKET: dict[BetType, str] = {
    "win": "単勝",
    "place": "複勝",
    "bracket": "枠連",
    "quinella": "馬連",
    "wide": "ワイド",
    "exacta": "馬単",
    "trio": "３連複",
    "trifecta": "３連単",
}
_CART = "bet-list-cart"
_RESULT = "bet-list-result"
_TOTAL = 'input[ng-model="vm.cAmountTotal"]'
_DIALOG = '[role="dialog"]:not([aria-hidden="true"]):visible'
_HOME = 'button[ui-sref="bet.basic"]:visible'
_REENTRY = re.compile(r"再度.{0,12}入力|再入力", re.DOTALL)


def _browser(stack: ExitStack) -> Page:
    # Playwright debug traces can contain raw fill arguments.
    if any(k in os.environ for k in ("DEBUG", "PWDEBUG", "DEBUGP", "INTERNAL_PW_GREENLET_DEBUG")):
        raise RuntimeError("Browser debug logging must be off")
    from playwright.sync_api import sync_playwright

    driver = stack.enter_context(sync_playwright())
    browser = driver.chromium.launch()
    stack.callback(browser.close)
    context = browser.new_context(
        accept_downloads=False,
        service_workers="block",
        locale="ja-JP",
        timezone_id="Asia/Tokyo",
        java_script_enabled=True,
        # The default height of 720 falls below JRA's 1024 x 768 recommendation.
        viewport={"width": 1280, "height": 900},
    )
    stack.callback(context.close)
    context.route(
        "**/*", lambda route: route.continue_() if route.request.url.startswith(_URL) else route.abort()
    )
    page = context.new_page()
    page.set_default_timeout(10000)
    return page


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("Unexpected PAT screen")


def _compact(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).split())


def _digits(value: str) -> int:
    _require(bool(re.fullmatch("[0-9]+", value)))
    return int(value)


def _integer(value: str, unit: str) -> int:
    text = _compact(value)
    _require(bool(re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)" + unit, text)))
    return int(text.removesuffix(unit).replace(",", ""))


def _course(rid: str) -> str:
    day = datetime.strptime(rid[:8], "%Y%m%d").date()
    _require((day - jra.today()).days in (0, 1))
    return f"{jra.TRACKS[int(rid[8:10]) - 1]}({'月火水木金土日'[day.weekday()]})"


def _verify(panel: Locator, order: PatPurchase, *, result: bool) -> None:
    """Read the displayed rows back, including the live values of editable inputs."""
    rid = order["race_id"]
    prefix = f"{_course(rid)}{int(rid[14:])}R"
    rows = panel.locator("tr:has(td.situation, td.vote-content, td.amount)")
    _require(rows.count() == len(order["bets"]))
    for i, bet in enumerate(order["bets"]):
        row = rows.nth(i)
        kind = bet["bet_type"]
        title = _compact(row.locator("td.vote-content").inner_text())
        expected = prefix + _compact(_MARKET[kind])
        suffix = "" if result else r"締切時刻:[0-9]{1,2}:[0-9]{2}"
        _require(bool(re.fullmatch(re.escape(expected) + suffix, title)))
        combo = _compact(row.locator("td.vote-content + td").inner_text())
        sep = "→" if kind in ("exacta", "trifecta") else "-"
        _require(tuple(_digits(n) for n in combo.split(sep)) == bet["numbers"])
        amount = row.locator("td.amount")
        if result:
            yen = _integer(amount.inner_text(), "円")
        else:
            yen = _digits(amount.locator("input").input_value()) * 100
        _require(yen == bet["amount_yen"])
    total = _integer(panel.locator("td.total .number").inner_text(), "")
    _require(total == order["total_amount_yen"])
    if not result:
        _require(panel.locator(_TOTAL).input_value() == str(total))


_AMOUNT_LABEL = r"入金額\s*[（(]\s*チャージ額\s*[）)]"


def _control(page: Page, pattern: str) -> Locator:
    name = re.compile(r"^\s*" + pattern + r"\s*$")
    return page.get_by_role("button", name=name).or_(page.get_by_role("link", name=name))


def _value(page: Page, label: str) -> Locator:
    # Read only the value adjacent to the exact label, never a page-wide amount.
    key = page.locator("th:visible, td:visible").filter(has_text=re.compile(r"^\s*" + label + r"\s*$"))
    return key.locator("xpath=following-sibling::td[1]")


def _deposit_number(page: Page) -> int:
    _require(page.url.startswith(_URL))
    number = _integer(_value(page, "本日入金回数").inner_text(), "回目")
    _require(number in (1, 2))
    return number


def _check_deposit(page: Page, amount: int, number: int) -> str:
    _require(_deposit_number(page) == number)
    _require(_integer(_value(page, _AMOUNT_LABEL).inner_text(), "円") == amount)
    bank = _compact(_value(page, "利用銀行").inner_text())
    _require(bool(bank))
    for label, expected in [(r"(?:入金)?手数料", 0), (r"(?:合計金額|引落金額|引き落とし金額)", amount)]:
        value = _value(page, label)
        if value.count():
            _require(_integer(value.inner_text(), "円") == expected)
    return bank


def _deposit(form: Page, amount: int, previous: int, pin: str) -> PatDeposit:
    """PC registered-bank deposit only. Never submit on an unknown screen."""
    form.get_by_text("入出金メニュー", exact=True).first.wait_for()
    _require(form.url.startswith(_URL))
    _control(form, r"入金指示(?:\s*[（(]購入資金のチャージ[）)])?").click()
    form.get_by_text(re.compile(r"^入金額\s*[（(]チャージ額[）)]\s*入力$")).wait_for()
    number = _deposit_number(form)
    _require(number > previous)
    field = _value(form, _AMOUNT_LABEL).locator("input:visible")
    field.fill(str(amount))
    _require(field.input_value() == str(amount))
    _control(form, "次へ").click()

    form.get_by_text("入金指示", exact=True).first.wait_for()
    bank = _check_deposit(form, amount, number)
    secret = _value(form, "暗証番号").locator('input[type="password"]:visible')
    secret.fill(pin)
    _require(secret.input_value() == pin)
    _require(_check_deposit(form, amount, number) == bank)
    submit = _control(form, "実行")
    _require(submit.count() == 1 and submit.is_enabled() and form.url.startswith(_URL))
    result = PatDeposit(amount_yen=amount, deposit_number=number, receipt_id=None, status="unknown")
    # Only this click can move funds. A lost response never authorizes a retry.
    with suppress(Exception):
        submit.click()
        form.get_by_text("入金指示完了", exact=True).first.wait_for()
        _require(_check_deposit(form, amount, number) == bank)
        receipt = _compact(_value(form, "受付ID").inner_text())
        _require(bool(re.fullmatch("[0-9]+", receipt)))
        result["receipt_id"] = receipt
        result["status"] = "accepted"
    return result


def _fill_login(page: Page, fields: dict[str, str]) -> None:
    _require(page.url.startswith(_URL))
    remember = page.locator('input[name="saveCookie"]')
    remember.uncheck()
    for name, value in fields.items():
        field = page.locator(f'input[name="{name}"]')
        _require(page.url.startswith(_URL))
        if name == "p":
            _require(field.get_attribute("type") == "password")
        field.fill(value)
        # A change handler can alter the value when the last field loses focus.
        field.blur()
    for name, value in fields.items():
        _require(page.locator(f'input[name="{name}"]').input_value() == value)
    _require(not remember.is_checked() and page.url.startswith(_URL))


class PatPage:
    # Only fixed stage descriptions can cross the login error boundary.
    login_error = "PAT login failed at the INET-ID screen"

    def __init__(self, stack: ExitStack) -> None:
        self.page = _browser(stack)
        self._pin = ""
        self._login_stage = "at the INET-ID step"

    def _reentry(self, where: str) -> str:
        return f"PAT requested re-entry {where} {self._login_stage}. Do not retry automatically"

    def login(self, subscriber_id: str, pin: str, pars_number: str, inet_id: str) -> None:
        page = self.page
        dialog_error = ""
        navigated = False

        def interrupted(dialog: Dialog) -> None:
            # The PC demo validates member input with a native alert. Never
            # retain the message, accept a prompt or continue after dismissal.
            nonlocal dialog_error
            if not dialog_error:
                if dialog.type == "alert" and _REENTRY.search(dialog.message):
                    dialog_error = self._reentry("in a browser alert")
                else:
                    dialog_error = "PAT displayed a browser dialog requiring review on the official site"
            with suppress(Exception):
                dialog.dismiss()
            with suppress(Exception):
                page.close()

        # Ignore background GETs. Even a POST response is only a timing marker.
        # Never collect URLs, headers or payloads.
        def responded(response: Response) -> None:
            request = response.request
            if not navigated and request.method == "POST" and request.resource_type in ("xhr", "fetch"):
                self._login_stage = "after a background POST response on the member form"

        def loaded(_page: Page) -> None:
            nonlocal navigated
            navigated = True
            self._login_stage = "after navigation"
            self.login_error = "PAT page loaded but the betting menu could not be verified"

        page.on("dialog", interrupted)
        try:
            page.goto(_URL)
            if not page.evaluate("navigator.cookieEnabled"):
                self.login_error = "PAT requires cookies. Stopped before entering login information"
                raise ValueError("Browser cookies disabled")
            _fill_login(page, {"inetid": inet_id})
            page.locator('a[title="ログイン"]').click()
            self._login_stage = "on the member form"
            self.login_error = "PAT member form could not be verified"
            _fill_login(page, {"i": subscriber_id, "p": pin, "r": pars_number})

            self.login_error = (
                "PAT member form submission could not be verified. Do not retry automatically"
            )
            page.on("response", responded)
            page.on("domcontentloaded", loaded)
            page.locator('a[title="ネット投票メニューへ"]').click()
            if not navigated:
                self.login_error = "PAT login did not reach a new page after the member form"
            self._wait_for_menu()
        finally:
            page.remove_listener("dialog", interrupted)
            page.remove_listener("response", responded)
            page.remove_listener("domcontentloaded", loaded)
            if dialog_error:
                self.login_error = dialog_error
        _require(not dialog_error)
        # The registered-bank screen requires the PAT PIN again.
        self._pin = pin

    def _wait_for_menu(self) -> None:
        page = self.page
        notice = page.locator('button.btn-ok[ui-sref="home"]:visible')
        # The menu can show the button before the limit or give way to a notice.
        # Wait for the currency unit, then validate the entire amount below.
        limit = page.locator('td:visible:text-is("購入限度額") + td:visible').filter(
            has_text=re.compile(r"\d\s*円")
        )
        ready = page.locator("body").filter(has=limit).filter(has=page.locator(_HOME))
        rejected = page.get_by_text(_REENTRY).and_(page.locator(":visible"))
        # On the live member page a background check can display an inline
        # message or an agreement *before* navigation to the betting menu.
        agreement = page.locator("#contract_area:visible")
        message = page.locator("#switch_area:visible")

        def wait_for(target: Locator) -> None:
            target.or_(rejected).or_(agreement).first.wait_for()
            _require(page.url.startswith(_URL))
            if agreement.count():
                self.login_error = "PAT requires the member to review the agreement on the official site"
                raise ValueError("PAT agreement required")
            if rejected.count():
                # PAT names all three member fields together. Do not infer
                # which field failed or include any site text in the error.
                where = "in page text"
                if message.count() == 1:
                    note = _compact(message.inner_text())
                    if _REENTRY.search(note) and all(
                        label in note for label in ("加入者番号", "暗証番号", "P-ARS")
                    ):
                        where = "of member details in page text"
                self.login_error = self._reentry(where)
                raise ValueError("PAT requested re-entry")

        menu = ready.or_(notice)
        wait_for(menu.or_(message))
        if message.count():
            # Return, retry and continue all use the same OK label. Only click
            # the control explicitly wired to continue to the betting menu.
            self.login_error = "PAT displayed a message requiring review on the official site"
            forward = message.locator(
                'input[type="button"][onclick="JavaScript:ReqModernFrame();return false;" i]:visible'
            )
            _require(forward.count() == 1 and _compact(forward.input_value()) == "OK")
            forward.click()
            wait_for(menu)
        _require(not message.count())
        if notice.count():
            _require(page.get_by_role("heading", name="重要なお知らせ", exact=True).count() == 1)
            _require(_compact(notice.inner_text()) == "OK")
            notice.click()
            wait_for(ready)
        _require(not notice.count() and not message.count())
        _integer(limit.inner_text(), "円")
        page.locator(_HOME).wait_for()
        _require(page.url.startswith(_URL))

    def _menu(self) -> None:
        page = self.page
        if page.locator(f"{_RESULT}:visible").count():
            page.locator(_RESULT).get_by_text("続けて投票する", exact=True).click()
        home = page.locator('a[ui-sref="home"]:visible:text-is("投票メニュー")')
        if not page.locator(_HOME).count():
            home.click()
        page.locator(_HOME).wait_for()

    def balance(self) -> int:
        self._menu()
        cell = self.page.locator('tr:visible > td:text-is("購入限度額") + td')
        return _integer(cell.inner_text(), "円")

    def history(self) -> list[PatReceipt]:
        self._menu()
        page = self.page
        page.locator("button.btn-reference").click()
        panel = page.locator("bet-refer .bet-refer-list:visible")
        panel.wait_for()
        try:
            _require(panel.locator("#refer-today").is_checked())
            count = panel.locator('td:text-is("受付番号数") + td').filter(has_text=re.compile(r"[0-9]"))
            expected = _integer(count.inner_text(), "件")
            rows = panel.locator("tr:has(td.receipt)")
            _require(rows.count() == expected)
            receipts: list[PatReceipt] = []
            for row in rows.all():
                number = row.locator("td.receipt a").inner_text().strip()
                _require(bool(re.fullmatch("[0-9]+", number)))
                receipts.append(
                    PatReceipt(
                        category=row.locator("td.type").inner_text().strip(),
                        receipt_number=number,
                        received_at=datetime.strptime(row.locator("time").inner_text(), "%H:%M").time(),
                    )
                )
            return receipts
        finally:
            panel.get_by_text("閉じる", exact=True).click()
            panel.wait_for(state="hidden")

    def deposit(self, amount: int, previous: int) -> PatDeposit:
        self._menu()
        page = self.page
        _require(bool(self._pin) and page.url.startswith(_URL))
        menu = _control(page, r"入出金(?:メニュー)?\s*・\s*ペイジー(?:入金)?")
        with page.expect_popup() as opened:
            menu.click()
        form = opened.value
        try:
            result = _deposit(form, amount, previous, self._pin)
        finally:
            with suppress(Exception):
                form.close()
        if result["status"] == "accepted":
            # A refresh error must not hide an already accepted instruction.
            with suppress(Exception):
                _control(page, "更新").click()
        return result

    def _set(self, bet: PatBet, index: int) -> None:
        page = self.page
        kind, numbers = bet["bet_type"], bet["numbers"]
        page.locator("#bet-basic-type").select_option(label=_MARKET[kind])
        if kind not in ("win", "place"):
            page.locator("#bet-basic-method").select_option(label="通常")
        if kind == "bracket":
            double = numbers[0] == numbers[1]
            same = page.get_by_text("ゾロ目", exact=True).and_(page.locator("button"))
            if double != ("on-small" in (same.get_attribute("class") or "").split()):
                same.click()
            if double:
                numbers = numbers[:1]
        for position, n in enumerate(numbers, 1):
            key = f"no{n}"
            if kind == "bracket":
                key = f"frameNo{n}"
            elif kind in ("exacta", "trifecta"):
                key = f"horse{position}_no{n}"
            page.locator(f'label[for="{key}"]').click()
        page.locator('input[aria-labelledby="select-list-amount-unit"]').fill(
            str(bet["amount_yen"] // 100)
        )
        page.locator('button:text-is("セット")').click()
        page.locator(".btn-vote-list .badge").filter(has_text=re.compile(rf"^\s*{index}\s*$")).wait_for()

    def prepare(self, order: PatPurchase) -> None:
        page = self.page
        self._menu()
        rid = order["race_id"]
        course = _course(rid)
        race = int(rid[14:])
        page.locator(_HOME).click()
        page.locator(".place-name").filter(has_text=course.replace("(", "（").replace(")", "）")).click()
        page.locator(f'.race-no .text:text-is("{race}")').click()
        page.locator("#bet-basic-type").wait_for()
        _require(
            _compact(page.locator("#select-course-race-course option:checked").text_content() or "")
            == course
        )
        name = page.locator("#select-course-race-race option:checked").text_content() or ""
        _require(name.startswith(f"{race}R"))
        _require(not page.locator(".btn-vote-list .badge").count())
        for i, bet in enumerate(order["bets"], 1):
            self._set(bet, i)
        page.locator('button:text-is("入力終了")').click()
        panel = page.locator(_CART)
        panel.locator(_TOTAL).fill(str(order["total_amount_yen"]))
        _verify(panel, order, result=False)

        # This opens the final confirmation dialog. Only its OK button submits.
        panel.locator('button:text-is("購入する")').click()
        dialog = page.locator(_DIALOG)
        prompt = _compact(dialog.locator(".dialog-body-contents").inner_text())
        _require(
            prompt.startswith(
                "投票内容と金額を送信してもよろしいですか?投票成立後は取消・変更は出来ません。"
            )
        )
        _verify(panel, order, result=False)
        _require(page.url.startswith(_URL))

    def confirm(self, order: PatPurchase, *, confirm_before: datetime | None = None) -> str | None:
        page = self.page
        button = (
            page.locator(_DIALOG)
            .filter(has_text="投票内容と金額を送信してもよろしいですか")
            .locator('button.btn-ok:text-is("OK")')
        )
        timeout = None
        if confirm_before is not None:
            remaining = int((confirm_before - datetime.now(timezone.utc)).total_seconds() * 1000)
            _require(remaining > 0)  # Playwright treats zero as no timeout.
            timeout = min(remaining, 10000)
        button.click(timeout=timeout)
        result = page.locator(f"{_RESULT}:visible")
        accepted = result.get_by_text("お客様の投票を受け付けました。", exact=True)
        rejected = page.locator(_DIALOG).filter(has_text="投票内容はすべて受け付けられませんでした。")
        accepted.or_(rejected).wait_for()
        if rejected.is_visible():
            _require(not accepted.is_visible())
            return None
        _verify(result, order, result=True)
        line = _compact(result.locator('.heading-line:has-text("受付番号")').inner_text())
        receipt = re.fullmatch(r"受付番号:([0-9]+)受付時刻:[0-9]{1,2}:[0-9]{2}受付組数:([0-9]+)", line)
        if not receipt or int(receipt[2]) != len(order["bets"]):
            raise ValueError("Unverified PAT receipt")
        return receipt[1]

    def logout(self) -> None:
        self._pin = ""
        page = self.page
        page.set_default_timeout(2500)
        if (
            not page.locator(f"{_RESULT}:visible").count()
            and page.locator(f"{_DIALOG} .btn-cancel").count()
        ):
            page.locator(f"{_DIALOG} .btn-cancel").click()
        if page.locator(f"{_CART}:visible").count():
            page.locator(_CART).get_by_text("閉じる", exact=True).click()
        logout = page.locator('a[ui-sref="logout"]:visible')
        if not logout.count():
            self._menu()
        logout.click()
        page.locator(_DIALOG).filter(has_text="ログアウトしますか").locator("button.btn-ok").click()
        page.get_by_text("ご利用ありがとうございました。", exact=True).wait_for()
