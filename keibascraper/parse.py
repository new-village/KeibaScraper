"""Shared conversion of JRA race, runner and horse fields."""

import re
from collections import Counter
from datetime import date, datetime, time
from itertools import combinations, permutations
from typing import cast

from bs4 import Tag

from .errors import ParseError
from .jra import TRACKS, race_key, text
from .records import BetType, Race, Runner


def integer(value: str) -> int | None:
    match = re.search(r"[+-]?\d+", value.replace(",", ""))
    return int(match[0]) if match else None


def decimal(value: str) -> float | None:
    match = re.search(r"\d+(?:\.\d+)?", value.replace(",", ""))
    return float(match[0]) if match else None


def clock(value: str) -> time | None:
    match = re.search(r"(\d+)時(\d+)分", value)
    return time(int(match[1]), int(match[2])) if match else None


def day(value: str) -> date | None:
    return datetime.strptime(value, "%Y年%m月%d日").date() if value else None


def grade(node: Tag) -> str | None:
    image = node.select_one(".grade_icon img")
    return str(image["alt"]) if image else None


def horse_id(node: Tag | None) -> str | None:
    if node:
        for link in node.select("a[href]"):
            match = re.search(r"pw01dud\d{2}(\d{10})/", str(link["href"]))
            if match:
                return match[1]
    return None


def person(node: Tag | None) -> tuple[str | None, str | None]:
    if not node:
        return None, None
    link = node.find("a")
    match = re.search(r"(?:kmk|cmk)\d(\d{5})/", str(link.get("onclick"))) if link else None
    name = text(link) if link else "".join(node.find_all(string=True, recursive=False)).strip()
    return match[1] if match else None, name or None


def expected_selections(kind: BetType, horses: list[int], frames: Counter[int]) -> set[tuple[int, ...]]:
    if kind in ("win", "place"):
        return {(n,) for n in horses}
    if kind == "bracket":
        return set(combinations(sorted(frames), 2)) | {(n, n) for n in frames if frames[n] > 1}
    size = 3 if kind in ("trio", "trifecta") else 2
    if kind in ("exacta", "trifecta"):
        return set(permutations(horses, size))
    return set(combinations(sorted(horses), size))


def selection(kind: BetType, numbers: tuple[int, ...]) -> tuple[int, ...]:
    size = 1 if kind in ("win", "place") else 3 if kind in ("trio", "trifecta") else 2
    if len(numbers) != size or min(numbers) < 1 or (kind != "bracket" and len(set(numbers)) != size):
        raise ParseError(f"Invalid {kind} selection: {numbers}")
    return numbers if kind in ("exacta", "trifecta") else tuple(sorted(numbers))


def new_race(rid: str | None) -> Race:
    race = cast(Race, dict.fromkeys(Race.__annotations__))
    if rid:
        race_key(rid)
        race["race_id"] = rid
        race["race_date"] = datetime.strptime(rid[:8], "%Y%m%d").date()
        race["track_code"] = rid[8:10]
        race["place"] = TRACKS[int(rid[8:10]) - 1]
        race["meeting"] = int(rid[10:12])
        race["meeting_day"] = int(rid[12:14])
        race["race_number"] = int(rid[14:])
    return race


def runner(rid: str | None, *, weight: str, place: str, elapsed: str, jockey: Tag | None) -> Runner:
    row = cast(Runner, dict.fromkeys(Runner.__annotations__))
    row["race_id"] = rid
    row["jockey_id"], row["jockey_name"] = person(jockey)
    mass = re.fullmatch(r"(\d+)(?:kg)?(?:[（(]([^）)]+)[）)])?", weight)
    if mass:
        row["weight"] = int(mass[1])
        if mass[2]:
            row["weight_diff"] = integer(mass[2])
            if row["weight_diff"] is None:
                row["weight_note"] = mass[2]
    else:
        row["weight_note"] = weight or None
    rank = re.fullmatch(r"(\d+)(.*)", place)
    if rank:
        row["rank"] = int(rank[1])
        row["status"] = rank[2] or None
    else:
        row["status"] = place or None
    timing = re.fullmatch(r"(?:(\d+):)?(\d+(?:\.\d+)?)", elapsed)
    if timing:
        row["finish_time_sec"] = int(timing[1] or 0) * 60 + float(timing[2])
    return row
