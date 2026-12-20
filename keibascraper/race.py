"""Entry and result screens share a race and a fixed set of runner fields."""

import re

from bs4 import Tag

from .errors import ParseError
from .jra import header, page, required, text
from .parse import (
    clock,
    decimal,
    grade,
    horse_id,
    integer,
    new_race,
    person,
    runner,
    selection,
)
from .records import (
    BetType,
    CornerPosition,
    Payout,
    Prize,
    Race,
    RaceData,
    Refund,
    Runner,
)

_MARKETS: dict[str, BetType] = {
    "win": "win",
    "place": "place",
    "wakuren": "bracket",
    "umaren": "quinella",
    "wide": "wide",
    "umatan": "exacta",
    "trio": "trio",
    "tierce": "trifecta",
}


def _prizes(node: Tag, label: str) -> list[Prize] | None:
    for unit in node.select(".prize_unit"):
        if label in text(unit, ".cap"):
            return [
                Prize(
                    rank=int(text(li, ".cap").rstrip("着")),
                    amount=float(text(li, ".num").replace(",", "")),
                )
                for li in unit.select("ol li")
            ] or None
    return None


def _details(node: Tag, rid: str) -> Race:
    race = new_race(rid)
    course = text(node, ".type .course")
    detail = text(node, ".course .detail").strip("（）")
    surface, _, direction = detail.partition("・")
    category = text(node, ".category")
    race["race_name"] = text(node, ".race_name") or None
    race["race_time"] = clock(text(node, ".time"))
    race["grade"] = grade(node)
    race["age_condition"] = category or None
    race["race_class"] = text(node, ".type .class") or None
    race["eligibility"] = text(node, ".type .rule") or None
    race["weight_rule"] = text(node, ".type .weight") or None
    race["surface"] = "障害" if "障害" in category else surface or None
    race["distance_m"] = integer(course)
    race["direction"] = direction.split()[0] if direction.strip() else None
    race["course_detail"] = detail or None
    race["weather"] = text(node, ".weather .txt") or None
    race["track_condition"] = text(node, ".baba li:not(.weather) .txt") or None
    race["prizes_man_yen"] = _prizes(node, "本賞金")
    race["bonuses_man_yen"] = _prizes(node, "付加賞")
    return race


def _horse(row: Tag, rid: str, entry: bool, last_3f: bool) -> Runner:
    # Entry rows also contain past starts with similarly named fields.
    cell = required(row, "td.horse")
    name = required(cell, ".name") if entry else cell
    jockey = row.select_one("td.jockey p.jockey" if entry else "td.jockey")
    trainer = row.select_one("td.horse .trainer" if entry else "td.trainer")
    weight = text(cell, ".result_line .weight") if entry else text(row, "td.h_weight")
    if entry and not weight and re.search(r"\d+\s*kg|計不", text(cell, ".result_line")):
        raise ParseError("Unknown entry weight field")
    status = text(row, "td.place") or text(cell, ".cancel, .status, .remove")
    if entry and not status:
        # Search only this horse's current odds cell, never the past-start columns.
        notice = re.search(r"取消|除外", text(cell, ".odds"))
        if notice:
            status = notice[0]
    result = runner(rid, weight=weight, place=status, elapsed=text(row, "td.time"), jockey=jockey)
    result["trainer_id"], result["trainer_name"] = person(trainer)
    result["training_center"] = text(trainer, ".division").strip("()（） ") or None
    # JRA places the marker next to the number on entries and the name on results.
    equipment = row.select_one("td.num") if entry else cell
    if equipment is not None:
        result["blinkers"] = equipment.select_one(".blinker") is not None
    sex_age = re.match(r"([^\d/]+)(\d+)", text(row, "td.jockey .age" if entry else "td.age"))
    frame = row.select_one("td.waku img")
    result["horse_id"] = horse_id(name)
    result["horse_name"] = text(name, "a") or text(name) or None
    result["horse_number"] = integer(text(row, "td.num"))
    result["bracket"] = integer(str(frame.get("alt"))) if frame else integer(text(row, "td.waku"))
    result["sex"] = sex_age[1] if sex_age else None
    result["age"] = int(sex_age[2]) if sex_age else None
    result["burden"] = decimal(text(row, "td.jockey .weight" if entry else "td.weight"))
    result["win_popularity"] = integer(text(row, "td.horse .pop_rank" if entry else "td.pop"))
    if entry:
        result["pre_rating"] = integer(text(row, "td.jockey .rating .num"))
    else:
        result["rating"] = integer(text(row, "td.rat"))
    result["margin"] = text(row, "td.margin") or None
    result["estimated_last_3f"] = decimal(text(row, "td.f_time")) if last_3f else None
    result["corner_positions"] = [
        CornerPosition(corner=int(str(li["title"]).split("コーナー")[0]), position=int(text(li)))
        for li in row.select("td.corner li")
        if text(li).isdigit()
    ] or None
    if not result["horse_name"] or (not entry and not status):
        raise ParseError(f"Incomplete runner row: {rid}")
    return result


def _payouts(area: Tag) -> list[Payout]:
    payouts: list[Payout] = []
    for item in area.select(".refund_unit:not(.restoration) li"):
        for line in item.select(".line"):
            if "発売なし" in str(line.get("aria-label")):
                continue
            kind = _MARKETS[str(item["class"][0])]
            numbers = tuple(map(int, re.findall(r"\d+", text(line, ".num"))))
            amount = integer(text(line, ".yen"))
            if amount is None:
                raise ParseError("Missing payout amount")
            payouts.append(
                Payout(
                    bet_type=kind,
                    numbers=selection(kind, numbers),
                    payout_yen=amount,
                    popularity=integer(text(line, ".pop")),
                )
            )
    if not payouts:
        raise ParseError("Empty payout table")
    return payouts


def _refunds(area: Tag) -> list[Refund]:
    refunds: list[Refund] = []
    for cell in area.select(".restoration dd"):
        description = cell.get_text(" ", strip=True)
        horses: list[int] = []
        brackets: list[int] = []
        for label, value in re.findall(r"(馬番|枠番|枠連)(.*?)(?=馬番|枠番|枠連|$)", description):
            (horses if label == "馬番" else brackets).extend(map(int, re.findall(r"\d+", value)))
        refunds.append(
            Refund(
                horse_numbers=horses or None, bracket_numbers=brackets or None, description=description
            )
        )
    return refunds


def _finish(doc: Tag, race: Race) -> None:
    for tr in doc.select(".result_time_data tr"):
        value = text(tr, "td")
        if "ハロン" in text(tr, "th"):
            race["lap_times"] = [float(t) for t in value.split("-")]
        else:
            for section, seconds in re.findall(r"([34])F\s*([\d.]+)", value):
                if section == "4":
                    race["race_last_4f"] = float(seconds)
                else:
                    race["race_last_3f"] = float(seconds)
    race["corner_order"] = [
        {"corner": int(text(tr, "th").split("コーナー")[0]), "order": text(tr, "td")}
        for tr in doc.select(".result_corner_place tr")
        if text(tr, "td")
    ] or None
    for panel in doc.select(".race_info_area .panel"):
        if text(panel, "h3") == "競走中の出来事等":
            race["incidents"] = [
                note for item in panel.select("li .txt") if (note := text(item))
            ] or None
    area = doc.select_one(".refund_area")
    if not area and (doc.select_one(".refund_unit") or doc.find(["h2", "h3"], string="払戻金")):
        raise ParseError("Missing payout section (.refund_area)")
    if area:
        race["payouts"] = _payouts(area)
        race["refunds"] = _refunds(area)


def _validate_result_columns(table: Tag) -> None:
    # Older results may lack whole columns. Empty cells under published
    # headings are valid (e.g. a scratched horse has no recorded weight).
    headers = required(table, "thead")
    if "馬体重" in text(headers) and not headers.select_one("th.h_weight"):
        raise ParseError("Unknown result weight header (h_weight)")
    known = {
        "age",
        "weight",
        "jockey",
        "time",
        "margin",
        "corner",
        "f_time",
        "h_weight",
        "trainer",
        "pop",
        "rating",
        "num",
        "waku",
    }
    expected = {
        "rat" if key == "rating" else key
        for th in headers.find_all("th")
        for key in th.get_attribute_list("class")
        if key in known
    }
    present = {key for td in table.find_all("td") for key in td.get_attribute_list("class")}
    missing = expected.difference(present)
    if missing:
        raise ParseError(f"Missing result columns: {', '.join(sorted(missing))}")


def parse_race(html: str, kind: str, rid: str) -> RaceData:
    doc = page(html, kind, rid)
    race = _details(header(doc, rid), rid)
    entry = kind == "entry"
    table = required(doc, "#syutsuba table" if entry else ".race_result_unit table")
    if not entry:
        _validate_result_columns(table)
    last_3f = "推定上り" in text(table, "th.f_time")
    rows = [_horse(tr, rid, entry, last_3f) for tr in table.select("tbody > tr")]
    if not rows:
        raise ParseError(f"Missing {kind} rows for {rid}")
    race["head_count"] = len(rows)
    if not entry:
        _finish(doc, race)
    return race, rows
