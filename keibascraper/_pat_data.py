"""Decode desktop PAT account and meeting data and validate regular orders."""

import json
import re
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, time

import requests

from .errors import PatClosedError, PatError
from .jra import race_key
from .records import BetType, PatBet, PatPurchase, PatReceipt

# IDs on the regular betting screen. Never derive these from Literal ordering.
_MARKET: dict[BetType, str] = {
    "win": "1",
    "place": "2",
    "bracket": "3",
    "quinella": "4",
    "wide": "5",
    "exacta": "6",
    "trio": "7",
    "trifecta": "8",
}
_CATEGORY = {"0": "JRA", "1": "WIN5", "2": "海外"}


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError
    return row


def _body(response: requests.Response) -> bytes:
    if response.status_code == 403:
        raise PatError("PAT access denied")
    if response.status_code != 200:
        raise PatError("Unexpected PAT HTTP status")
    return response.content


def check_hours(body: bytes) -> None:
    """Only an explicit notice is evidence of closure."""
    if any("投票受付時間外".encode(enc) in body for enc in ("euc_jp", "cp932", "utf-8")):
        raise PatClosedError()


def check_landing(response: requests.Response) -> None:
    """Identify the INET-ID step, not login success."""
    body = _body(response)
    check_hours(body)
    if not re.search(rb"""name\s*=\s*["']inetid["']""", body, re.IGNORECASE):
        raise PatError("Unrecognized PAT landing page")


def read(response: requests.Response) -> dict[str, object]:
    """Decode the PAT response, including an optional UTF-8 BOM. Never echo it."""
    try:
        data = json.loads(_body(response).decode("utf-8-sig"), object_pairs_hook=_unique)
        if isinstance(data, dict) and data.get("erc") == "000":
            return data
    except (ValueError, RecursionError):
        pass
    raise PatError("Unverified PAT response")


def _digits(value: object, size: int) -> str:
    if not isinstance(value, str) or len(value) != size or not value.isascii() or not value.isdigit():
        raise PatError("Invalid PAT numeric field")
    return value


def _clock(hhmm: str) -> time:
    if int(hhmm[:2]) > 23 or int(hhmm[2:]) > 59:
        raise PatError("Invalid PAT time")
    return time(int(hhmm[:2]), int(hhmm[2:]))


def limit_yen(data: dict[str, object]) -> int:
    # Five digits for remaining lines, ten for 100-yen units and six for HHMMSS.
    field = _digits(data.get("mzj"), 21)
    _clock(field[15:19])
    if int(field[19:]) > 59:
        raise PatError("Invalid PAT time")
    return int(field[5:15]) * 100


def history(data: dict[str, object]) -> list[PatReceipt]:
    count = int(_digits(data.get("ukn"), 4))
    rows = data.get("ub")
    if "ub" in data and rows is None and count == 0:
        return []
    if not isinstance(rows, list) or len(rows) != count:
        raise PatError("PAT receipt count mismatch")
    receipts = []
    seen = set()
    for raw in rows:
        row = _digits(raw, 10)
        number = row[:4]
        category = _CATEGORY.get(row[9])
        if not category or number in seen:
            raise PatError("Ambiguous PAT receipt")
        seen.add(number)
        receipts.append(
            PatReceipt(category=category, receipt_number=number, received_at=_clock(row[4:8]))
        )
    return receipts


def racecard(data: dict[str, object]) -> dict[int, int]:
    """Map horse numbers to frame numbers. This alone does not establish eligibility."""
    rows = data.get("de")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 18:
        raise PatError("Invalid PAT racecard")
    frames = {}
    for row in rows:
        fields = row.split(",") if isinstance(row, str) else []
        if len(fields) != 16:
            raise PatError("Invalid PAT runner")
        frame = int(_digits(fields[0], 1))
        horse = int(_digits(fields[1], 2))
        if not 1 <= frame <= 8 or not 1 <= horse <= 18 or horse in frames:
            raise PatError("Invalid PAT runner")
        frames[horse] = frame
    return frames


def _meeting(rid: str) -> str:
    race_key(rid)
    weekday = datetime.strptime(rid[:8], "%Y%m%d").isoweekday() % 7 + 1
    return f"{int(rid[8:10]):X}{weekday}{rid[10:14]}"


def _race(data: dict[str, object], rid: str) -> tuple[str, str]:
    """The demo omits the full date. A separate public entry check is still needed."""
    meetings, races = data.get("mg"), data.get("jg")
    if not isinstance(meetings, list) or not isinstance(races, list) or len(meetings) != len(races):
        raise PatError("Invalid PAT meeting list")
    key = _meeting(rid)
    matches = [
        (m[0], r)
        for m, r in zip(meetings, races)
        if isinstance(m, str) and len(m) == 10 and m[1:7] == key
    ]
    if len(matches) != 1 or not isinstance(matches[0][1], list):
        raise PatError("Missing or ambiguous PAT meeting")
    index = int(rid[14:]) - 1
    code, group = matches[0]
    race = group[index] if index < len(group) else None
    if not isinstance(race, str) or not re.fullmatch("[0-9]{7}[0-9A-F]{19}", race):
        raise PatError("Missing PAT race")
    _clock(race[:4])
    if race[6] != "0" or not re.fullmatch("[A-Z]", code):
        raise PatError("Race unavailable")
    return code, race


def card_key(data: dict[str, object], rid: str) -> str:
    return _race(data, rid)[0] + rid[14:]


def check_guide(
    data: dict[str, object], rid: str, frames: dict[int, int], bets: Sequence[PatBet] = ()
) -> None:
    _, race = _race(data, rid)
    if not frames or set(frames) != set(range(1, int(race[4:6]) + 1)):
        raise PatError("Race unavailable or inconsistent with card")

    # The guide uses one bit per market and two bits per frame or runner.
    markets = f"{int(race[7:9], 16):08b}"
    stalls = f"{int(race[9:13], 16):016b}"
    runners = f"{int(race[17:], 16):036b}"
    active = {n for n in frames if runners[2 * n - 2 : 2 * n] == "11"}
    available = Counter(frames[n] for n in active)
    for bet in bets:
        market, numbers = bet["bet_type"], bet["numbers"]
        if markets[int(_MARKET[market]) - 1] != "1":
            raise PatError("Market unavailable")
        if market == "bracket":
            for frame, needed in Counter(numbers).items():
                if stalls[2 * frame - 2 : 2 * frame] != "11" or available[frame] < needed:
                    raise PatError("Frame unavailable")
        elif not active.issuperset(numbers):
            raise PatError("Runner unavailable")


def lines(order: PatPurchase) -> list[str]:
    """Encode reviewed PatOrder rows, one regular selection per line, without transport padding."""
    rid = order["race_id"]
    meeting = _meeting(rid)
    race = f"{meeting[0]}{int(rid[14:]):X}{meeting[1]}"
    result = []
    for i, bet in enumerate(order["bets"]):
        # Three 18-bit selections, most significant bit first, then two reserved bits.
        # The reviewed order already handles repeated frames and ordered markets.
        mask = sum(1 << (56 - 18 * slot - number) for slot, number in enumerate(bet["numbers"]))
        kind = _MARKET[bet["bet_type"]]
        units = bet["amount_yen"] // 100
        result.append(f"100{i:02X}{race}0{kind}{mask:014X}{units:04X}")
    return result


def check_body(body: object, order: PatPurchase) -> None:
    """Check the serialized order, including the full race ID absent from the bit fields."""
    if isinstance(body, bytes):
        try:
            obj = json.loads(body, object_pairs_hook=_unique)
            if (
                isinstance(obj, dict)
                and set(obj) == {"race_id", "nb", "tot"}
                and obj["race_id"] == order["race_id"]
            ):
                check_cart(obj, order)
                return
        except (ValueError, RecursionError):
            pass
    raise PatError("Unverified PAT request")


def check_cart(data: dict[str, object], order: PatPurchase) -> None:
    rows = data.get("nb")
    if (
        not isinstance(rows, list)
        or len(rows) != len(order["bets"])
        or int(_digits(data.get("tot"), 12)) != order["total_amount_yen"]
        or sum(b["amount_yen"] for b in order["bets"]) != order["total_amount_yen"]
    ):
        raise PatError("Unverified PAT cart")
    # Read back each slot independently of the encoder. Check the reserved bits too.
    rid = order["race_id"]
    weekday = (datetime.strptime(rid[:8], "%Y%m%d").weekday() + 1) % 7 + 1
    for index, (row, bet) in enumerate(zip(rows, order["bets"])):
        if not isinstance(row, str) or not re.fullmatch(r"100[0-9A-F]{5}0[1-8][0-9A-F]{18}", row):
            raise PatError("Invalid PAT row")
        bits = f"{int(row[10:24], 16):056b}"
        slots = tuple(int(bits[i : i + 18], 2) for i in (0, 18, 36))
        numbers = bet["numbers"]
        if (
            int(row[3:5], 16) != index
            or int(row[5], 16) != int(rid[8:10])
            or int(row[6], 16) != int(rid[14:])
            or int(row[7], 16) != weekday
            or row[9] != _MARKET[bet["bet_type"]]
            or int(row[24:], 16) * 100 != bet["amount_yen"]
            or bits[54:] != "00"
            or any(
                slot != (2 ** (18 - numbers[i]) if i < len(numbers) else 0)
                for i, slot in enumerate(slots)
            )
        ):
            raise PatError("PAT order mismatch")


def receipt(data: dict[str, object], order: PatPurchase) -> str | None:
    """Only complete, matching decisions can resolve an order."""
    if data.get("erc") != "000" or not {"ss", "ch", "uk", "rti"}.issubset(data):
        raise PatError("Incomplete PAT response")
    if data["ss"] is not None or data["ch"] is not None:
        raise PatError("Changed PAT selections")
    if data.get("sbn") == "00000":
        # A deadline or cancellation on every matching line. No acceptance
        # number, time or stake may contradict an explicit full rejection.
        rows = data.get("nb")
        expected = lines(order)
        if (
            data.get("tot") == "0" * 12
            and data["uk"] is None
            and data["rti"] is None
            and isinstance(rows, list)
            and len(rows) == len(expected)
            and all(
                isinstance(row, str) and row[:1] in {"2", "3", "A"} and row[1:] == line[1:]
                for row, line in zip(rows, expected)
            )
        ):
            return None
        raise PatError("Unverified PAT rejection")
    check_cart(data, order)
    if int(_digits(data.get("sbn"), 5)) != len(order["bets"]):
        raise PatError("Unverified PAT receipt")
    _clock(_digits(data.get("rti"), 4))
    number = _digits(data.get("uk"), 4)
    if number == "0000":
        raise PatError("Missing PAT receipt number")
    return number
