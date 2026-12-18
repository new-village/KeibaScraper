"""JRA profiles and the individual starts published on the same page."""

import base64
import hashlib
import json
import re
from unicodedata import normalize

from bs4 import Tag

from .errors import ParseError
from .jra import page, required, text
from .parse import day, decimal, grade, horse_id, integer, new_race, runner
from .records import Horse, HorseData, Race, Runner

_RESULT = re.compile(r"pw01sde\d{2}(\d{2})(\d{4})(\d{6})(\d{8})/")


_HISTORY_FIELDS = {
    "date",
    "course",
    "race",
    "dist",
    "baba",
    "num",
    "pop",
    "place",
    "jockey",
    "weight",
    "h_weight",
    "time",
    "rate",
}


def _columns(table: Tag) -> list[str | None]:
    """Resolve the header once, allowing extra columns without shifting known ones."""
    columns: list[str | None] = []
    for th in table.select("thead tr > th"):
        keys = _HISTORY_FIELDS.intersection(th.get_attribute_list("class"))
        if len(keys) > 1:
            raise ParseError(f"Ambiguous history header: {text(th)}")
        columns.append(next(iter(keys), None))
    invalid = sorted(key for key in _HISTORY_FIELDS if columns.count(key) != 1)
    if invalid:
        raise ParseError(f"Missing or duplicate history columns: {', '.join(invalid)}")
    return columns


def _synthetic_id(race: Race) -> str | None:
    """Keep this encoding stable across releases and independent of the horse."""
    if race["race_date"] is None:
        return None
    date_key = race["race_date"].strftime("%Y%m%d")
    labels = (race["place"], race["race_name"], race["surface"])
    normalized = [normalize("NFKC", label).strip() if label else None for label in labels]
    fields = [date_key, *normalized, race["distance_m"]]
    payload = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(payload).digest()
    return date_key + "X" + base64.b32encode(digest)[:7].decode("ascii")


def _start(tr: Tag, horse: Horse, columns: list[str | None]) -> tuple[Race, Runner] | None:
    cells = tr.find_all("td", recursive=False)
    if len(cells) != len(columns):
        raise ParseError("History row width does not match the header")
    fields = {key: cell for key, cell in zip(columns, cells) if key}
    race_cell = fields["race"]
    classes = race_cell.get_attribute_list("class")
    # JRA lists transfers alongside starts, including races without result links.
    if (
        "move" in classes
        and text(race_cell) in {"JRAへ転入", "JRAより転出"}
        and not race_cell.find("a")
        and not any(text(cell) for key, cell in fields.items() if key not in {"date", "race"})
    ):
        return None
    if "race" not in classes:
        raise ParseError("History race cell does not match the header")
    values = {key: text(cell) for key, cell in fields.items()}
    link = race_cell.find("a")
    match = _RESULT.search(str(link.get("href"))) if link else None
    if link and not match and "accessS" in str(link):
        raise ParseError("Unrecognized history link")
    rid = match[4] + match[1] + match[3] if match else None
    race = new_race(rid)
    when = day(values["date"])
    if match and (
        match[2] != match[4][:4] or race["race_date"] != when or race["place"] != values["course"]
    ):
        raise ParseError(f"History link does not match race: {rid}")
    race["race_date"] = when
    race["place"] = values["course"] or None
    race["race_name"] = values["race"] or None
    race["grade"] = grade(race_cell)
    race["surface"] = re.sub(r"[\d,]+.*", "", values["dist"]) or None
    race["distance_m"] = integer(normalize("NFKC", values["dist"]))
    race["track_condition"] = values["baba"] or None
    race["head_count"] = integer(values["num"])
    if rid is None:
        race["race_id"] = _synthetic_id(race)
    row = runner(
        race["race_id"],
        place=values["place"],
        jockey=fields["jockey"],
        weight=values["h_weight"],
        elapsed=values["time"],
    )
    row["horse_id"] = horse["horse_id"]
    row["horse_name"] = horse["horse_name"]
    row["win_popularity"] = integer(values["pop"])
    row["burden"] = decimal(values["weight"])
    row["rating"] = integer(values["rate"])
    return race, row


def parse_horse(html: str, hid: str) -> HorseData:
    doc = page(html, "horse", hid)
    heading = required(doc, "h1 .txt .opt")
    if text(heading) != "競走馬情報" or not heading.parent:
        raise ParseError("Unexpected horse heading")
    name = "".join(heading.parent.find_all(string=True, recursive=False)).strip()
    profile = required(doc, "#horse_detail .profile")
    for link in profile.select(".sanku"):
        link.decompose()
    fields = {text(dl, "dt"): required(dl, "dd") for dl in profile.select("dl")}
    if not name or "生年月日" not in fields:
        raise ParseError(f"Missing horse profile for {hid}")

    def value(key: str) -> str | None:
        return text(fields.get(key)) or None

    horse = Horse(
        horse_id=hid,
        horse_name=name,
        birth_date=day(value("生年月日") or ""),
        sex=value("性別"),
        coat_color=value("毛色"),
        owner=value("馬主名"),
        breeder=value("生産牧場"),
        birthplace=value("産地"),
        sire_id=horse_id(fields.get("父")),
        sire_name=value("父"),
        dam_id=horse_id(fields.get("母")),
        dam_name=value("母"),
        damsire_id=horse_id(fields.get("母の父")),
        damsire_name=value("母の父"),
        granddam_id=horse_id(fields.get("母の母")),
        granddam_name=value("母の母"),
    )
    table = doc.select_one("#race_unit .race_detail table")
    if not table:
        if re.search(r"未出走|出走.*(?:ありません|ございません)", text(doc, "#horse_detail")):
            return horse, []
        raise ParseError(f"Missing history for {hid}")
    rows = table.select("tbody > tr")
    # Before a horse's debut JRA may replace the entire history with one notice.
    if (
        len(rows) == 1
        and not table.find("thead")
        and len(rows[0].find_all("td")) == 1
        and text(rows[0], "td > .no_data") == "該当するデータがありません。"
    ):
        return horse, []
    columns = _columns(table)
    if not rows and "未出走" not in text(doc, "#horse_detail"):
        raise ParseError("Missing horse history rows")
    return horse, [start for tr in rows if (start := _start(tr, horse, columns)) is not None]
