"""Generate small JRA-style streams, without storing any downloaded reports."""

import tempfile
import unittest
from io import BytesIO
from itertools import combinations
from unittest.mock import patch

import requests
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject

import keibascraper as ks
from keibascraper import votes

RID = "2026122006050601"
INDEX = """<ul><li>5回 阪神6日</li><li><a href="2026/20261220-hyo-hanshin.pdf">発売票数</a></li></ul>
<ul><li>5回 中山6日</li><li><a href="2026/20261220-hyo-nakayama.pdf">発売票数</a></li></ul>"""
WIN = ["??100????20???①100?1????", "①????", "②?20?", "③?"]
PAIR = ["??100??①②60?1????", "①②????", "①③40", "②③0"]
ORDERED = ["??100??②①40?1????", "①②20", "①③20", "②①????", "②③10", "③①10", "③②0"]
TRIPLE = ["3??100??①②③100?1????", "①②③????"]
TRIFECTA = ["3??100??②①③50?1????", "①②③10", "①③②10", "②①③????", "②③①10", "③①②10", "③②①10"]


def pdf():
    writer = PdfWriter()

    def page(race, groups, subset=False):
        p = writer.add_blank_page(width=595, height=842)
        fonts = DictionaryObject()
        p["/Resources"][NameObject("/Font")] = fonts
        fonts[NameObject("/F")] = DictionaryObject({NameObject("/Encoding"): NameObject("/Identity-H")})
        if subset:
            # Three circled numbers followed by ten digits.
            names = [NameObject(f"/c{i + 32:03}") for i in range(10, 23)]
            enc = DictionaryObject({NameObject("/Differences"): ArrayObject([NumberObject(10), *names])})
            fonts[NameObject("/S")] = DictionaryObject({NameObject("/Encoding"): enc})

        def draw(y, size, text):
            if subset and size == 5:
                raw = bytes(10 + "①②③0123456789".find(c) for c in text)
                return f"/S 1 Tf 4 0 0 5 33 {y} Tm <{raw.hex()}> Tj"

            def glyph(c):
                if c == "?":
                    return 1
                return 9872 + int(c) if c.isdigit() and c.isascii() else 7555 + "①②③".index(c)

            raw = b"".join(glyph(c).to_bytes(2, "big") for c in text)
            return f"/F 1 Tf 4 0 0 {size} 33 {y} Tm 0 0 Td [<{raw.hex()}> 0] TJ"

        commands = [draw(805, 7, f"330612026??5??????6??12?20??????{race}??")]
        for group in groups:
            for i, line in enumerate(group):
                commands.append(
                    draw(
                        805 - 9 * len(commands),
                        6 if i == 0 and group[0].startswith(("?", "3")) else 5,
                        line,
                    )
                )
        stream = DecodedStreamObject()
        stream.set_data(("BT 0 Tc " + " ".join(reversed(commands)) + " ET").encode())
        p[NameObject("/Contents")] = stream

    page(1, [WIN, WIN, PAIR, ORDERED, PAIR, TRIPLE, TRIFECTA[:2]])
    page(1, [TRIFECTA[2:]])
    page(2, [WIN, WIN, PAIR, ORDERED, PAIR, TRIPLE, TRIFECTA], subset=True)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def response(body, status=200):
    r = requests.Response()
    r.status_code = status
    r._content = body.encode("cp932") if isinstance(body, str) else body
    return r


@patch("requests.Session.get")
class Reports(unittest.TestCase):
    def test_get(self, get):
        get.side_effect = [response(INDEX), response(pdf())]
        with patch.object(ks.Client, "_reserve"):
            data = ks.load("votes", RID)
        self.assertTrue(get.call_args.args[0].endswith("20261220-hyo-nakayama.pdf"))
        self.assertEqual(data.keys(), ks.VotesData.__required_keys__)
        self.assertEqual(data["race_id"], RID)
        self.assertEqual(data["bracket"], [])
        first, refund, missing = data["win"]
        self.assertEqual(
            first,
            {
                "race_id": RID,
                "numbers": (1,),
                "votes": 100,
                "amount_yen": 10000,
                "total_votes": 100,
                "vote_share": 1.0,
                "popularity": 1,
                "is_winner": True,
                "refunded": False,
            },
        )
        self.assertTrue(refund["refunded"])
        self.assertEqual(refund["amount_yen"], 2000)
        self.assertIsNone(refund["vote_share"])
        self.assertIsNone(refund["popularity"])
        self.assertFalse(missing["refunded"])
        for key in ("votes", "amount_yen", "vote_share", "popularity"):
            self.assertIsNone(missing[key])
        self.assertEqual([r["popularity"] for r in data["exacta"]], [2, 2, 1, 4, 4, None])
        self.assertEqual(data["wide"][-1]["vote_share"], 0.0)
        self.assertEqual(data["trifecta"][2]["numbers"], (2, 1, 3))
        self.assertTrue(data["trifecta"][2]["is_winner"])

    def test_reuse_clear_and_refresh(self, get):
        get.side_effect = [response(INDEX), response(pdf())] * 3
        with tempfile.TemporaryDirectory() as path:
            with ks.Client(interval=0, cache_dir=path) as c:
                c.load("votes", RID)["win"][0]["votes"] = 0
                self.assertEqual(c.load("votes", RID)["win"][0]["votes"], 100)
                self.assertEqual(c.load("votes", RID[:-1] + "2")["win"][0]["votes"], 100)
                self.assertEqual(get.call_count, 2)
                c.load("votes", RID, force_refresh=True)
                self.assertEqual(get.call_count, 4)
            with ks.Client(interval=0, cache_dir=path) as c:
                c.load("votes", RID)
                self.assertEqual(get.call_count, 4)
                self.assertEqual(c.clear_cache("votes", RID[:-1] + "2"), 1)
                c.load("votes", RID)
                self.assertEqual(get.call_count, 6)

    def test_disable_cache(self, get):
        get.side_effect = [response(INDEX), response(pdf())] * 2
        with ks.Client(interval=0, cache_ttl={"votes": 0}) as c:
            c.load("votes", RID)
            c.load("votes", RID)
            self.assertEqual(get.call_count, 4)

    def test_absent(self, get):
        get.side_effect = [
            response("<title>年度別全成績（PDF）</title>"),
            response(INDEX),
            response("", 404),
            response(INDEX),
            response(pdf()),
        ]
        with ks.Client(interval=0) as c:
            for rid in (RID, RID, RID[:-1] + "3"):
                with self.assertRaises(ks.DataNotFoundError) as error:
                    c.load("votes", rid)
                self.assertEqual((error.exception.data_type, error.exception.entity_id), ("votes", rid))

    def test_errors(self, get):
        get.side_effect = [
            response("", 503),
            response("maintenance"),
            response(INDEX),
            response(b"<html>maintenance</html>"),
            response(INDEX.replace("5回", "4回")),
            response(pdf()),
        ]
        with ks.Client(interval=0, retries=0) as c:
            with self.assertRaises(ValueError):
                c.load("votes", "20260522XLW5Q23W")
            with self.assertRaises(ks.FetchError):
                c.load("votes", RID)
        with ks.Client(interval=0) as c:
            for rid in (RID, RID, RID.replace("0506", "0406")):
                with self.assertRaises(ks.ParseError):
                    c.load("votes", rid)


class Validation(unittest.TestCase):
    def test_dead_heat(self):
        rows = votes._market(RID, "win", ["??100??①50?1????②50?1????", "①????", "②????", "③0"], 0)
        self.assertEqual([row["is_winner"] for row in rows], [True, True, False])
        with self.assertRaises(ks.ParseError):
            votes._market(RID, "win", [WIN[0] + "①100?1????", *WIN[1:]], 0)

    def test_invalid_pdf(self):
        with self.assertLogs("pypdf"), self.assertRaises(ks.ParseError):
            votes.parse_report(b"%PDF-broken", RID[:-2])

    def test_brackets(self):
        cells = [f"?{i}?{j}?1" for i, j in combinations(range(1, 9), 2)]
        rows = votes._market(RID, "bracket", ["??30???8?8?2?1????", *cells, "?8?8?????"], 9)
        self.assertEqual(rows[-1]["numbers"], (8, 8))
        self.assertTrue(rows[-1]["is_winner"])

    def test_reject_inconsistent_report(self):
        for old, new in [
            ("??100", "??101"),
            ("②?20?", "②?22?"),
            ("1????", "2????"),
            ("①????", "①100"),
            ("③?", "②?"),
            ("③?", "bad"),
            ("??100", "bad"),
        ]:
            with self.subTest(old=old, new=new), self.assertRaises(ks.ParseError):
                votes._market(RID, "win", [line.replace(old, new) for line in WIN], 0)
        with self.assertRaises(ks.ParseError):
            votes._race(RID, [WIN])
