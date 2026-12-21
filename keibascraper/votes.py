"""JRA publishes one ticket report per meeting day, in print order."""

import re
from collections import Counter, defaultdict
from io import BytesIO
from itertools import groupby
from typing import TYPE_CHECKING, NamedTuple

from bs4 import BeautifulSoup

from .errors import DataNotFoundError, ParseError
from .jra import TRACKS
from .parse import expected_selections
from .records import BetType, Vote, VotesData

if TYPE_CHECKING:
    from pypdf import PageObject

BASE = "https://www.jra.go.jp/datafile/seiseki/report/"
# The order differs from the odds screens. Small fields have no bracket market.
_MARKETS: tuple[BetType, ...] = (
    "win",
    "place",
    "bracket",
    "quinella",
    "exacta",
    "wide",
    "trio",
    "trifecta",
)
_TITLE = re.compile(r"^\d{5}(\d{4})\?\?(\d+)\?+(\d+)\?\?(\d+)\?(\d+)\?+(\d+)\?\?")
# '?' represents a non-numeric glyph. Only numbers and their positions are needed.
_HEAD = re.compile(r"3?\?+(\d+)(?:\?{4}(\d+)\?)?\?{2}(.+)")
_KEY = r"([①-⑱]{1,3}|\?[1-8]\?[1-8]\?)"
_HIT = re.compile(_KEY + r"(\d+)\?(\d+)\?{4}")
_CELL = re.compile(_KEY + r"(\d+|\?\d+\?|\?{4}|\?)")


def report_url(html: str, rid: str) -> str:
    doc = BeautifulSoup(html, "html.parser")
    place = TRACKS[int(rid[8:10]) - 1]
    pattern = rf"{rid[:4]}/{rid[:8]}-hyo-[a-z]+\.pdf"
    links = doc.select('a[href*="-hyo-"]')
    if not links and "年度別全成績" not in doc.get_text() and "発売票数" not in doc.get_text():
        raise ParseError(f"Missing ticket report index for {rid}")
    for link in links:
        path = str(link["href"]).removeprefix("/datafile/seiseki/report/")
        if not re.fullmatch(pattern, path):
            continue
        group = link.find_parent("ul")
        match = re.match(r"(\d+)回\s*(\D+?)(\d+)日", group.get_text(strip=True)) if group else None
        if not match:
            raise ParseError(f"Unknown meeting in ticket index for {rid}")
        if match[2].strip() == place and f"{int(match[1]):02}{int(match[3]):02}" == rid[10:14]:
            return BASE + path
    raise DataNotFoundError("votes", rid, "No published JRA ticket report for this meeting")


class _Glyph(NamedTuple):
    x: float
    font: str
    code: int
    size: float


def _font_tables(page: "PageObject") -> dict[str, dict[int, int]]:
    # JRA mixes Identity-H text with subset fonts. The latter encode the
    # glyph number as /c033, /c034, ... in the PDF Differences array.
    fonts: dict[str, dict[int, int]] = {}
    resources = page["/Resources"]
    if not isinstance(resources, dict):
        raise ParseError("Missing ticket fonts")
    for name, font_ref in resources["/Font"].items():
        encoding = font_ref.get_object()["/Encoding"]
        if not isinstance(encoding, dict):
            continue
        table: dict[int, int] = {}
        index = 0
        for item in encoding.get("/Differences", []):
            if isinstance(item, int):
                index = item
            else:
                if re.fullmatch(r"/c[0-9]+", str(item)):
                    table[index] = int(item[2:]) - 32
                index += 1
        if table:
            fonts[name] = table

    return fonts


def _text_rows(page: "PageObject", fonts: dict[str, dict[int, int]]) -> list[list[_Glyph]]:
    # Read text runs in page coordinates. JRA emits some pages bottom first.
    rows: dict[int, list[_Glyph]] = defaultdict(list)
    stream = page.get_contents()
    if stream is None:
        raise ParseError("Empty ticket page")
    font = ""
    width = size = x = y = spacing = 0.0
    for args, op in stream.operations:
        if op == b"Tf":
            font = args[0]
        elif op == b"Tm":
            width, _, _, size, x, y = map(float, args)
        elif op in (b"TD", b"Td"):
            x += float(args[0]) * width
            y += float(args[1]) * size
        elif op == b"Tc":
            spacing = float(args[0])
        elif op in (b"Tj", b"TJ") and y <= 810:
            pos = x
            for arg in args[0] if op == b"TJ" else args:
                if isinstance(arg, (int, float)):
                    pos -= float(arg) * width / 1000
                    continue
                raw = arg.original_bytes
                if font in fonts:
                    codes = [fonts[font].get(b, -1) for b in raw]
                else:
                    codes = [int.from_bytes(raw[i : i + 2], "big") for i in range(0, len(raw), 2)]
                for code in codes:
                    rows[round((842 - y) * 2)].append(_Glyph(pos, font, code, size))
                    pos += width * (1 + spacing)

    return [sorted(rows[k]) for k in sorted(rows)]


def _page_rows(page: "PageObject", prefix: str, count: int) -> tuple[str, int, list[tuple[bool, str]]]:
    fonts = _font_tables(page)
    title, *lines = _text_rows(page, fonts)
    # 6 pt headings and 5 pt table cells. Continuation pages reuse field size.
    first = any(g.size > 5.4 for g in lines[0])
    body = lines[int(first)][0]
    tops = {name: max(t.values()) for name, t in fonts.items()}
    if first and tops.get(body.font, 0) > 18:
        count = tops[body.font] - 9 - body.code
        if not 1 <= count <= 18:
            raise ParseError("Invalid horse numbers in ticket report")

    def decode(g: _Glyph) -> str:
        code = g.code
        if g.font not in tops:
            if 9872 <= code <= 9881:
                return str(code - 9872)
            if 7555 <= code <= 7572:
                return chr(ord("①") + code - 7555)
            return "?"
        top = tops[g.font]
        if top <= 18:  # Only circled numbers use this subset.
            return chr(ord("①") + code - 1)
        # Fully encoded reports put circled numbers directly before digits 0..9.
        zero = top - 9
        if code >= zero:
            return str(code - zero)
        if g.font == body.font and code >= zero - count:
            return chr(ord("①") + code - zero + count)
        return "?"

    match = _TITLE.match("".join(map(decode, title)))
    if not match:
        raise ParseError("Unknown ticket heading")
    year, meeting, day, month, date, race = map(int, match.groups())
    if (
        f"{year:04}{month:02}{date:02}{meeting:02}{day:02}" != prefix[:8] + prefix[10:]
        or not 1 <= race <= 12
    ):
        raise ParseError("Ticket heading does not match meeting")
    output: list[tuple[bool, str]] = []
    for row in lines:
        if any(g.size > 5.4 for g in row):
            line = "".join(map(decode, row))
            if output and output[-1][0]:  # Dead heats can wrap the winners.
                line = output.pop()[1] + line
            output.append((True, line))
        else:
            # Twelve columns, separated by 44 points.
            for _, cell in groupby(row, lambda g: int((g.x - 29) // 44)):
                output.append((False, "".join(map(decode, cell))))
    return prefix + f"{race:02}", count, output


def _numbers(key: str) -> tuple[int, ...]:
    if len(key) == 5:
        return int(key[1]), int(key[3])
    return tuple(ord(c) - ord("①") + 1 for c in key)


def _market(rid: str, kind: BetType, lines: list[str], count: int) -> list[Vote]:
    header = _HEAD.fullmatch(lines[0])
    if not header or not header[3] or _HIT.sub("", header[3]):
        raise ParseError(f"Invalid {kind} heading for {rid}")
    total, returned = int(header[1]), int(header[2] or 0)
    hits = _HIT.findall(header[3])
    winners = {_numbers(k): (int(v), int(p)) for k, v, p in hits}
    if len(winners) != len(hits):
        raise ParseError(f"Repeated {kind} winner for {rid}")
    rows: list[Vote] = []
    counts: Counter[int] = Counter()
    valid = refunds = 0
    for text in lines[1:]:
        match = _CELL.fullmatch(text)
        if not match:
            raise ParseError(f"Invalid {kind} cell for {rid}")
        nums, raw = _numbers(match[1]), match[2]
        hit = raw == "????"
        if hit != (nums in winners):
            raise ParseError(f"Inconsistent {kind} winner for {rid}")
        refund = raw.startswith("?") and len(raw) > 1 and not hit
        # The table replaces winning counts with stars; they appear in the heading.
        if hit:
            value: int | None = winners[nums][0]
        else:
            value = None if raw == "?" else int(raw.strip("?"))
        if refund:
            refunds += value or 0
        elif value:
            valid += value
            counts[value] += 1
        rows.append(
            Vote(
                race_id=rid,
                numbers=nums,
                votes=value,
                amount_yen=None if value is None else value * 100,
                total_votes=total,
                vote_share=None if refund or value is None or not total else value / total,
                popularity=None,
                is_winner=hit,
                refunded=refund,
            )
        )

    if kind == "win":
        count = len(rows)
    if not 1 <= count <= 18:
        raise ParseError(f"Invalid field size for {rid}")
    # Frames with two or more horses start at the outside.
    frames = Counter(range(1, 9))
    frames.update(range(max(1, 17 - count), 9))
    expected = expected_selections(kind, list(range(1, count + 1)), frames)
    if (
        len(rows) != len(expected)
        or {r["numbers"] for r in rows} != expected
        or not winners.keys() <= expected
    ):
        raise ParseError(f"Incomplete {kind} selections for {rid}")
    if (valid, refunds) != (total, returned):
        raise ParseError(f"Inconsistent {kind} totals for {rid}")

    ranks = {}
    position = 1
    for number in sorted(counts, reverse=True):
        ranks[number] = position
        position += counts[number]
    for row in rows:
        value = row["votes"]
        if value and not row["refunded"]:
            row["popularity"] = ranks[value]
        if row["is_winner"] and row["popularity"] != winners[row["numbers"]][1]:
            raise ParseError(f"Inconsistent {kind} popularity for {rid}")
    return rows


def _race(rid: str, sections: list[list[str]]) -> VotesData:
    data = VotesData(
        race_id=rid, win=[], place=[], bracket=[], quinella=[], wide=[], exacta=[], trio=[], trifecta=[]
    )
    markets = [m for m in _MARKETS if m != "bracket" or len(sections[0]) - 1 > 8]
    if len(markets) != len(sections):
        raise ParseError(f"Incomplete ticket markets for {rid}")
    for kind, lines in zip(markets, sections, strict=True):
        data[kind] = _market(rid, kind, lines, len(data["win"]))
    return data


def parse_report(raw: bytes, prefix: str) -> dict[str, VotesData]:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    sections: dict[str, list[list[str]]] = {}
    count = 0
    if not raw.startswith(b"%PDF-"):
        raise ParseError("Expected a ticket PDF")
    try:
        with PdfReader(BytesIO(raw)) as reader:
            for page in reader.pages:
                rid, count, lines = _page_rows(page, prefix, count)
                groups = sections.setdefault(rid, [])
                for heading, line in lines:
                    if heading:
                        groups.append([])
                    groups[-1].append(line)
    except (PyPdfError, OSError, OverflowError, AttributeError) as exc:
        raise ParseError("Invalid ticket PDF") from exc
    if not sections:
        raise ParseError("Empty ticket report")
    return {rid: _race(rid, groups) for rid, groups in sections.items()}


def snapshot(data: VotesData) -> VotesData:
    result = data.copy()
    for kind in _MARKETS:
        result[kind] = [row.copy() for row in data[kind]]
    return result
