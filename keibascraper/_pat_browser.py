"""Desktop PAT UI. Keep the optional browser and its cookies separate from JRADB."""

from __future__ import annotations

import os
import re
import unicodedata
from contextlib import ExitStack
from datetime import datetime
from typing import TYPE_CHECKING

from . import jra
from .records import BetType, PatBet, PatPurchase, PatReceipt

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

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


def _browser(stack: ExitStack) -> Page:
    # Playwright debug traces can contain raw fill arguments.
    if any(k in os.environ for k in ("DEBUG", "PWDEBUG", "DEBUGP", "INTERNAL_PW_GREENLET_DEBUG")):
        raise RuntimeError("Browser debug logging must be off")
    from playwright.sync_api import sync_playwright

    driver = stack.enter_context(sync_playwright())
    browser = driver.chromium.launch()
    stack.callback(browser.close)
    context = browser.new_context(
        accept_downloads=False, service_workers="block", locale="ja-JP", timezone_id="Asia/Tokyo"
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


class PatPage:
    def __init__(self, stack: ExitStack) -> None:
        self.page = _browser(stack)

    def login(self, subscriber_id: str, pin: str, pars_number: str, inet_id: str) -> None:
        page = self.page
        page.goto(_URL)
        for fields, title in (
            ({"inetid": inet_id}, "ログイン"),
            ({"i": subscriber_id, "p": pin, "r": pars_number}, "ネット投票メニューへ"),
        ):
            _require(page.url.startswith(_URL))
            page.locator('input[name="saveCookie"]').uncheck()
            for name, value in fields.items():
                page.locator(f'input[name="{name}"]').fill(value)
            page.locator(f'a[title="{title}"]').click()
        notice = 'button.btn-ok[ui-sref="home"]:visible'
        # The menu shell can render before the mandatory notice.
        ready = page.locator('td:visible:text-is("購入限度額") + td').filter(
            has_text=re.compile(r"[0-9]")
        )
        ready.or_(page.locator(notice)).first.wait_for()
        if page.locator(notice).count():
            page.locator(notice).click()
        ready.wait_for()
        page.locator(_HOME).wait_for()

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

    def confirm(self, order: PatPurchase) -> str | None:
        page = self.page
        page.locator(_DIALOG).filter(has_text="投票内容と金額を送信してもよろしいですか").locator(
            'button.btn-ok:text-is("OK")'
        ).click()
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
