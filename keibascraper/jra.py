"""JRA desktop links, calendar navigation and shared page checks."""

import re
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

from bs4 import BeautifulSoup, Tag

from .errors import DataNotFoundError, ParseError

Number = int | str
JST = timezone(timedelta(hours=9))
TRACKS = ("札幌", "函館", "福島", "新潟", "東京", "中山", "中京", "京都", "阪神", "小倉")
MEETING = re.compile(r"pw01([ds])rl\d{2}(\d{2})(\d{4})(\d{4})(\d{8})/[A-F0-9]{2}")


def cname(body: str) -> str:
    """Reproduce the suffix observed on JRA links, including the slash in the sum."""
    total = sum((i ^ (i >> 4)) * ord(ch) for i, ch in enumerate(body + "/"))
    return f"{body}/{(33 * total - 112) % 256:02X}"


def today() -> date:
    return datetime.now(JST).date()


def race_key(rid: str) -> str:
    if not isinstance(rid, str) or not re.fullmatch("[0-9]{16}", rid):
        raise ValueError("Expected a 16-digit race ID (YYYYMMDD + track, meeting, day, race)")
    datetime.strptime(rid[:8], "%Y%m%d")
    if not (
        1 <= int(rid[8:10]) <= 10 and 1 <= int(rid[14:]) <= 12 and int(rid[10:12]) and int(rid[12:14])
    ):
        raise ValueError(f"Invalid race ID: {rid}")
    return rid[8:10] + rid[:4] + rid[10:] + rid[:8]


def number(value: Number) -> int:
    if type(value) is int or (isinstance(value, str) and re.fullmatch("[0-9]+", value)):
        return int(value)
    raise ValueError("Expected an integer or a string of digits")


def text(node: Tag | None, selector: str = "") -> str:
    if node and selector:
        node = node.select_one(selector)
    return node.get_text(strip=True) if node else ""


def required(node: Tag, selector: str) -> Tag:
    tag = node.select_one(selector)
    if not tag:
        raise ParseError(f"Missing JRA element {selector}")
    return tag


def page(html: str, kind: str, entity: str) -> BeautifulSoup:
    doc = BeautifulSoup(html, "html.parser")
    title = text(doc.title)
    if not title or "エラー" in title:
        raise ParseError(f"Unexpected JRA page for {kind} {entity}: {title}")
    if kind == "calendar":
        return doc
    for notice in (
        "掲載は終了",
        "成績が確定していません",
        "まだ発表されていません",
        "まだ掲載されていません",
        "該当するデータがありません",
        "指定されたレースでは該当する情報がありません",
    ):
        if notice in html and not doc.select_one(".race_header, #horse_detail"):
            raise DataNotFoundError(kind, entity, notice)
    return doc


def header(doc: Tag, rid: str) -> Tag:
    node = required(doc, ".race_header")
    d = datetime.strptime(rid[:8], "%Y%m%d")
    place = TRACKS[int(rid[8:10]) - 1]
    label = re.sub(r"\s+|（[^）]+）", "", text(node, ".date"))
    expected = f"{d.year}年{d.month}月{d.day}日{int(rid[10:12])}回{place}{int(rid[12:14])}日"
    race = required(node, ".race_number img").get("alt")
    if label != expected or race != f"{int(rid[14:])}レース":
        raise ParseError(f"Race mismatch for {rid}: {label} {race}")
    return node


def _schedule_only(doc: Tag) -> bool:
    """Between meetings JRA sometimes shows only the publication timetable."""
    main = doc.select_one("#contentsBody > #main")
    if not main or len(main.find_all(recursive=False)) != 2:
        return False
    return (
        text(main, ":scope > .contents_header > h2") == "今週の出馬表"
        and text(main, ":scope > #schedule_list .block_header h2") == "出馬表掲載スケジュール"
        and any(
            text(row, ".cap") and "出馬表" in text(row, ".txt")
            for row in main.select("#schedule_list > ul.schedule > li")
        )
        and not main.select_one("table, form, [onclick], a:not([href^='/faq/'])")
    )


def meetings(doc: Tag, kind: str, target: date) -> dict[str, str]:
    if kind == "s":
        label = f"{target.year}年{target.month}月"
        if not any(text(x) == label for x in doc.select("#past_result .current")):
            raise ParseError("Unexpected month on JRA calendar")
    elif "出馬表 開催選択" not in text(doc, "title"):
        raise ParseError("Unexpected entry calendar")
    found = {}
    prefix = f"pw01{kind}rl"
    for link in doc.select(f"a[onclick*='{prefix}'], a[href*='{prefix}']"):
        token = MEETING.search(str(link.get("onclick", "")) + " " + str(link.get("href", "")))
        if not token or token[1] != kind or token[3] != token[5][:4]:
            raise ParseError("Invalid meeting link")
        found[token[5] + token[2] + token[4]] = token[0]
    if not found:
        if kind == "d" and _schedule_only(doc):
            return {}
        area = doc.select_one("#past_result" if kind == "s" else "#contentsBody") or doc
        if not re.search(
            r"開催(?:予定)?(?:は|が)ありません|出馬表(?:は|が)(?:まだ)?(?:未掲載|発表されていません|掲載されていません|ありません)",
            text(area),
        ):
            raise ParseError(f"Missing meeting links for {target} ({kind})")
    return found


def race_links(doc: Tag, prefix: str, kind: str) -> dict[str, str]:
    key = race_key(prefix + "01")
    pattern = re.compile(rf"pw01{kind}de\d{{2}}{key[:10]}(\d{{2}}){key[12:]}/[A-F0-9]{{2}}")
    found = {}
    for link in doc.select("tbody .race_num a"):
        match = pattern.search(str(link.get("href")) + str(link.get("onclick")))
        if not match or not 1 <= int(match[1]) <= 12:
            raise ParseError("Invalid race link or mismatched meeting")
        found[prefix + match[1]] = match[0]
    if not found:
        raise ParseError("Missing JRA race selection table")
    return found


def calendar(target: date, monthly: bool, fetch: Callable[[str, str], str]) -> list[str]:
    current = today()
    ym = target.strftime("%Y%m")
    this_month = current.strftime("%Y%m")
    found = {}

    def read(kind: str, token: str) -> BeautifulSoup:
        return page(fetch(kind, token), "calendar", token)

    if target < current or (monthly and ym == this_month):
        token = cname("pw01skl" + ("10" if ym < this_month else "00") + ym)
        found.update(meetings(read("s", token), "s", target))
    if target >= current or (monthly and ym == this_month):
        entries = meetings(read("d", cname("pw01dli00")), "d", target)
        # Past entry cards can still list races removed from the results.
        today_key = current.strftime("%Y%m%d")
        found.update((prefix, token) for prefix, token in entries.items() if prefix[:8] >= today_key)
    # A meeting can lose individual races or end early. Only the selection
    # page lists the actual race numbers, including gaps after cancellations.
    period = ym if monthly else target.strftime("%Y%m%d")
    ids: set[str] = set()
    for prefix, token in sorted(found.items()):
        if prefix.startswith(period):
            ids.update(race_links(read(token[4], token), prefix, token[4]))
    return sorted(ids)
