"""Seven JRA screens form one eight-market snapshot."""

import re
from collections import Counter
from datetime import time
from itertools import combinations, permutations
from typing import get_args

from bs4 import Tag

from . import jra
from .errors import ParseError
from .jra import cname, header, page, required, text
from .parse import clock, selection
from .records import BetType, Odds, OddsData

_MARKETS: tuple[BetType, ...] = get_args(BetType)
_TABLES: dict[str, tuple[BetType, str]] = {
    "3": ("bracket", "waku"),
    "4": ("quinella", "umaren"),
    "5": ("wide", "wide"),
    "6": ("exacta", "umatan"),
    "7": ("trio", "fuku3"),
    "8": ("trifecta", "tan3"),
}


def tokens(key: str) -> dict[str, str]:
    return {
        code: cname(f"pw15{code}ou10{key}Z" + ("99" if code == "7" else "")) for code in ("1", *_TABLES)
    }


def _row(rid: str, kind: BetType, numbers: tuple[int, ...], value: str, stamp: time | None) -> Odds:
    row = Odds(
        race_id=rid,
        numbers=selection(kind, numbers),
        odds=None,
        odds_min=None,
        odds_max=None,
        source_time=stamp,
        odds_note=None,
    )
    numeric = re.sub(r"\s+", "", value.replace(",", ""))
    if re.fullmatch(r"\d+(?:\.\d+)?", numeric) and kind not in ("place", "wide"):
        row["odds"] = float(numeric)
    elif re.fullmatch(r"\d+(?:\.\d+)?[-〜～]\d+(?:\.\d+)?", numeric) and kind in ("place", "wide"):
        low, high = map(float, re.split("[-〜～]", numeric))
        if low > high:
            raise ParseError(f"Inverted odds range: {value}")
        row["odds_min"], row["odds_max"] = low, high
    elif value and not re.search(r"\d", value):
        row["odds_note"] = value
    else:
        raise ParseError(f"Invalid {kind} odds: {value!r}")
    return row


def _matrix(table: Tag, kind: BetType, rid: str, stamp: time | None) -> list[Odds]:
    if kind == "trifecta":
        group = table.find_parent("li")
        if group is None:
            raise ParseError("Missing trifecta group")
        prefix = tuple(int(text(n)) for n in group.select(".p_line .num", limit=2))
    elif kind == "bracket":
        prefix = (int(str(required(table, "caption img")["alt"])[1]),)
    else:
        prefix = tuple(map(int, text(table, "caption").split("-")))
    rows = []
    for body in table.find_all("tbody", recursive=False):
        for tr in body.find_all("tr", recursive=False):
            cells = [child for child in tr.children if isinstance(child, Tag)]
            if len(cells) != 2 or cells[0].name != "th" or cells[1].name != "td":
                raise ParseError(f"Unexpected {kind} matrix row")
            value = text(cells[1])
            if value:  # JRA leaves impossible combinations blank.
                rows.append(_row(rid, kind, (*prefix, int(text(cells[0]))), value, stamp))
    return rows


def _expected(kind: BetType, horses: list[int], frames: Counter[int]) -> set[tuple[int, ...]]:
    if kind == "bracket":
        return set(combinations(sorted(frames), 2)) | {(n, n) for n in frames if frames[n] > 1}
    size = 3 if kind in ("trio", "trifecta") else 2
    if kind in ("exacta", "trifecta"):
        return set(permutations(horses, size))
    return set(combinations(sorted(horses), size))


def _source_time(line: str, race_date: str, fetched_date: str) -> time | None:
    """Return midnight for advance odds, the live clock, or None for a final page."""
    if "前日" in line:
        return time.min
    final = "最終" in line or "確定" in line
    match = re.search(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日", line)
    if match:
        update = f"{match[1] or race_date[:4]}{int(match[2]):02}{int(match[3]):02}"
    elif final and fetched_date >= race_date:
        # Historical final odds may be retrieved years after the race.
        return None
    else:
        update = fetched_date
    stamp = None if final else clock(line)
    if not final and stamp is None:
        raise ParseError(f"Unrecognized odds time: {line}")
    return stamp if update == race_date else time.min


def parse_odds(pages: dict[str, str], rid: str) -> OddsData:
    # header() verifies every page against rid, so all rows share it even across markets.
    data = OddsData(
        race_id=rid,
        source_time=None,
        win=[],
        place=[],
        bracket=[],
        quinella=[],
        wide=[],
        exacta=[],
        trio=[],
        trifecta=[],
    )
    fetched_date = pages.get("_fetched_date") or jra.today().strftime("%Y%m%d")
    race_time: time | None = None
    horses: list[int] = []
    frames: Counter[int] = Counter()
    for code in ("1", *_TABLES):
        doc = page(pages[code], "odds", rid)
        race_header = header(doc, rid)
        if race_time is None:
            race_time = clock(text(race_header, ".date_line .time"))
        listing = doc.find(id="odds_list")
        tables = listing.find_all("table") if listing else []
        if not tables:
            if re.search(
                "発売前|まだ発売していません|発売しておりません|発売はありません|発売対象外", text(doc)
            ):
                continue
            raise ParseError(f"Missing odds tables for screen {code}")

        # Check the menu only on a redirect to the win/place screen.
        if code != "1" and "tanpuku" in tables[0].get_attribute_list("class"):
            menu = doc.select("ul.pills a[onclick*='ou']")
            if menu and not any(f"pw15{code}ou" in str(a["onclick"]) for a in menu):
                continue
            raise ParseError(f"Unexpected win/place page for screen {code}")
        line = text(required(doc, ".refresh_line .time"))
        stamp = _source_time(line, rid[:8], fetched_date)
        if stamp is None:
            stamp = race_time
        if code == "1":
            singles = [t for t in tables if "tanpuku" in t.get_attribute_list("class")]
            if len(singles) != 1:
                raise ParseError("Missing or duplicate win/place table")
            for tr in singles[0].select("tbody > tr"):
                n = int(text(tr, "td.num"))
                horses.append(n)
                image = tr.select_one(".waku img")
                if image:
                    frames[int(str(image["alt"])[1])] = int(
                        str(required(tr, "td.waku").get("rowspan", "1"))
                    )
                data["win"].append(_row(rid, "win", (n,), text(tr, ".odds_tan"), stamp))
                place = tr.select_one(".odds_fuku")
                if place:
                    data["place"].append(_row(rid, "place", (n,), text(place), stamp))
            if (
                not horses
                or len(set(horses)) != len(horses)
                or len(data["place"]) not in (0, len(horses))
            ):
                raise ParseError("Invalid win/place table")
            if not data["place"] and "複勝" in text(singles[0], "thead"):
                raise ParseError("Missing place odds")
            continue
        kind, css = _TABLES[code]
        rows = data[kind]
        for table in tables:
            if css in table.get_attribute_list("class"):
                rows.extend(_matrix(table, kind, rid, stamp))
        expected = _expected(kind, horses, frames)
        if not rows or len(rows) != len(expected) or {r["numbers"] for r in rows} != expected:
            raise ParseError(f"Missing or inconsistent {kind} odds for {rid}")

    # Every row in a market comes from one page. Weight its time by the row count
    # without traversing thousands of combinations. Counter breaks ties by first use.
    counts: Counter[time] = Counter()
    for market in _MARKETS:
        rows = data[market]
        if not rows:
            continue
        stamp = rows[0]["source_time"]
        if stamp is None and race_time is not None:
            # A later page supplied the start time missing from this final page.
            stamp = race_time
            for row in rows:
                row["source_time"] = stamp
        if stamp is not None:
            counts[stamp] += len(rows)
    if counts:
        data["source_time"] = counts.most_common(1)[0][0]
    return data
