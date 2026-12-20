"""Small excerpts of JRA screens, no network required."""

import re
import unittest
from datetime import date, time
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

import keibascraper as ks
from keibascraper.parse import selection

RID = "2026121309050401"
HID = "2022105102"


def fixture(kind):
    return (Path(__file__).parent / "fixtures" / f"{kind}.html").read_text(encoding="utf-8")


@patch.object(ks.Client, "_request")
class Records(unittest.TestCase):
    def test_entry_result(self, request):
        request.side_effect = [fixture("entry"), fixture("result")]
        entry, before = ks.load("entry", RID)
        result, after = ks.load("result", RID)
        for race in [entry, result]:
            self.assertEqual(race.keys(), ks.Race.__required_keys__)
            self.assertEqual(race["race_time"], time(10, 1))
            self.assertEqual(race["prizes_man_yen"][0], {"rank": 1, "amount": 590.0})
            self.assertEqual(race["distance_m"], 1400)
        for row in before + after:
            self.assertEqual(row.keys(), ks.Runner.__required_keys__)
            self.assertTrue({"owner", "breeder", "opponent_name"}.isdisjoint(row))
            self.assertEqual(row["sex"], "牝")
            self.assertEqual(row["age"], 2)
        self.assertIsNone(entry["payouts"])
        self.assertIsNone(entry["incidents"])
        self.assertIsNone(result["incidents"])
        self.assertEqual(before[0]["training_center"], "栗東")
        self.assertIsNone(after[0]["training_center"])
        self.assertEqual(result["refunds"], [])
        self.assertEqual(len(result["payouts"]), 12)
        self.assertEqual(result["corner_order"][0]["corner"], 3)
        self.assertTrue(result["lap_times"])
        self.assertIsNotNone(result["race_last_4f"])
        self.assertIsNotNone(result["race_last_3f"])
        self.assertEqual(before[0]["horse_id"], "2024107134")
        self.assertEqual(before[0]["trainer_name"], "石橋 守")
        self.assertEqual(before[0]["trainer_id"], "01140")
        self.assertEqual(before[0]["jockey_id"], "01037")
        self.assertEqual(before[0]["weight_diff"], -2)
        self.assertEqual(after[0]["finish_time_sec"], 86.0)
        self.assertEqual(after[0]["corner_positions"][0], {"corner": 3, "position": 3})
        self.assertEqual(after[1]["status"], "中止")
        self.assertIsNone(after[1]["rank"])

    def test_blinkers_and_training_center(self, request):
        entry = (
            fixture("entry")
            .replace(
                '<td class="num">1</td>',
                '<td class="num">1<span class="horse_icon blinker"><img alt="ブリンカー着用"/></span></td>',
            )
            .replace("(栗東)", "（美浦）", 1)
        )
        # A marker in a previous start must not mark the current entry.
        entry = entry.replace(
            '<td class="horse">', '<td class="past"><span class="blinker"></span></td><td class="horse">'
        )
        result = fixture("result").replace(
            "バンブトンウーノ</a>",
            'バンブトンウーノ</a><div class="icon blinker"><img alt="ブリンカー着用"/></div>',
        )
        request.side_effect = [entry, result]
        _, before = ks.load("entry", RID)
        _, after = ks.load("result", RID)
        self.assertIs(before[0]["blinkers"], True)
        self.assertIs(before[1]["blinkers"], False)
        self.assertIs(after[0]["blinkers"], False)
        self.assertIs(after[1]["blinkers"], True)
        self.assertEqual(before[0]["training_center"], "美浦")
        self.assertEqual(before[0]["trainer_name"], "石橋 守")
        self.assertEqual(before[0]["horse_number"], 1)
        self.assertEqual(after[1]["horse_name"], "バンブトンウーノ")
        self.assertEqual(request.call_count, 2)

    def test_result_incidents(self, request):
        request.return_value = (
            fixture("result")
            + """
        <div class="race_info_area">
          <div class="panel"><h3>その他</h3><ul><li><span class="txt">別の注記</span></li></ul></div>
          <div class="panel narrow">
            <h3 class="sub_header">競走中の出来事等</h3>
            <div class="content"><ul class="dot_list">
              <li><span class="dot">・</span><span class="txt">直線で斜行。（被害馬：３番）</span></li>
              <li><span class="dot">・</span><span class="txt">競走中止。</span></li>
            </ul></div>
          </div>
        </div>"""
        )
        race, _ = ks.load("result", RID)
        self.assertEqual(race["incidents"], ["直線で斜行。（被害馬：３番）", "競走中止。"])

    def test_ratings_have_different_sources(self, request):
        entry = fixture("entry").replace(
            '<td class="jockey">',
            '<td class="jockey"><div class="rating"><span class="num">116</span></div>',
            1,
        )
        result = fixture("result").replace(
            '<td class="pop">1</td>', '<td class="pop">1</td><td class="rat">120</td>', 1
        )
        request.side_effect = [entry, result]
        _, before = ks.load("entry", RID)
        _, after = ks.load("result", RID)
        self.assertEqual(before[0]["pre_rating"], 116)
        self.assertIsNone(before[0]["rating"])
        self.assertIsNone(after[0]["pre_rating"])
        self.assertEqual(after[0]["rating"], 120)
        self.assertIsNone(before[1]["pre_rating"])
        self.assertIsNone(after[1]["rating"])

    def test_early_entry(self, request):
        body = re.sub(r'<div class="cell weight">508kg.*?</div>', "", fixture("entry"))
        body = re.sub('<td class="(num|waku)">.*?</td>', "", body)
        request.return_value = body.replace("pw01dud00", "unlinked")
        _, rows = ks.load("entry", RID)
        for key in ("weight", "weight_diff", "horse_id", "horse_number", "bracket", "rank"):
            self.assertIsNone(rows[0][key])
        self.assertIsNone(rows[0]["blinkers"])
        self.assertEqual(rows[0]["horse_name"], "メイショウアンブル")

    def test_status_and_weights(self, request):
        request.return_value = (
            fixture("entry")
            .replace('<div class="odds">', '<div class="odds">取消')
            .replace("(-2)", "(0)")
        )
        _, rows = ks.load("entry", RID)
        self.assertEqual(rows[0]["status"], "取消")
        self.assertEqual(rows[0]["weight_diff"], 0)
        request.return_value = fixture("result").replace("推定上り", "平均1F").replace("(-2)", "(計不)")
        _, rows = ks.load("result", RID)
        self.assertIsNone(rows[0]["estimated_last_3f"])
        self.assertEqual(rows[0]["weight_note"], "計不")
        self.assertIsNone(rows[0]["weight_diff"])

    def test_refund(self, request):
        body = fixture("result").replace(
            '<div class="refund_area">',
            """<div class="refund_area">
          <div class="refund_unit restoration"><dd>返還馬番　16番 返還枠番　1枠 3枠</dd></div>
          <div class="refund_unit"><li class="wakuren"><div class="line" aria-label="枠連、発売なし"></div></li></div>""",
        )
        request.return_value = body
        race, _ = ks.load("result", RID)
        self.assertEqual(race["refunds"][0]["horse_numbers"], [16])
        self.assertEqual(race["refunds"][0]["bracket_numbers"], [1, 3])
        self.assertEqual(selection("trio", (4, 2, 1)), (1, 2, 4))
        self.assertEqual(selection("exacta", (2, 1)), (2, 1))
        with self.assertRaises(ks.ParseError):
            selection("trio", (1, 1, 2))

    def test_horse(self, request):
        request.return_value = fixture("horse")
        horse, history = ks.load("horse", HID)
        request.assert_called_once()
        self.assertEqual(horse.keys(), ks.Horse.__required_keys__)
        self.assertEqual(horse["owner"], "(有)サンデーレーシング")
        self.assertEqual(horse["breeder"], "ノーザンファーム")
        for race, row in history:
            self.assertIsNone(race["incidents"])
            self.assertIsNone(row["blinkers"])
            self.assertIsNone(row["training_center"])
            self.assertEqual(row.keys(), ks.Runner.__required_keys__)
            self.assertTrue({"owner", "breeder", "opponent_name"}.isdisjoint(row))
        self.assertEqual(horse["sire_id"], "2012102013")
        self.assertEqual(horse["dam_name"], "ライジングクロス")
        self.assertIsNone(horse["dam_id"])
        self.assertEqual(horse["birth_date"], date(2022, 3, 21))
        foreign, domestic = history
        self.assertEqual(foreign[0]["race_id"], "20251005XMQYSUQ5")
        self.assertEqual(foreign[1]["race_id"], foreign[0]["race_id"])
        self.assertIsNone(foreign[0]["race_number"])
        self.assertIsNone(foreign[0]["track_code"])
        self.assertEqual(foreign[1]["weight_note"], "計不")
        self.assertIsNone(foreign[1]["sex"])
        self.assertEqual(domestic[0]["race_id"], "2025060105021211")
        self.assertEqual(domestic[1]["race_id"], domestic[0]["race_id"])
        self.assertEqual(domestic[1]["horse_id"], HID)
        self.assertEqual(domestic[1]["rank"], 1)
        self.assertEqual(domestic[1]["rating"], 120)
        self.assertIsNone(domestic[1]["pre_rating"])

    def test_synthetic_ids_match_across_horses(self, request):
        html = (
            fixture("horse")
            .replace("2025年10月5日", "2026年5月22日")
            .replace("<td>仏</td>", "<td>園田</td>")
            .replace("凱旋門賞", "3歳C1二")
            .replace("芝2400", "ダ1400")
        )
        request.return_value = html
        _, starts = ks.load("horse", HID)
        race, row = starts[0]
        self.assertEqual(race["race_id"], "20260522XLW5Q23W")
        self.assertEqual(row["race_id"], race["race_id"])
        request.return_value = (
            html.replace("3歳C1二", "　３歳Ｃ１二 ")
            .replace("ダ1400", "ﾀﾞ１，４００")
            .replace("<td>重</td>", "<td>良</td>")
            .replace("<td>17</td>", "<td>7</td>")
            .replace("<td>14</td>", "<td>取消</td>")
            .replace('alt="GⅠ"', 'alt="GⅡ"')
        )
        _, other = ks.load("horse", "2023104348")
        self.assertNotEqual(other[0][1]["horse_id"], row["horse_id"])
        self.assertEqual(other[0][1]["status"], "取消")
        self.assertEqual(other[0][0]["race_id"], race["race_id"])
        self.assertEqual(other[0][1]["race_id"], race["race_id"])
        request.return_value = html.replace("2026年5月22日", "2026年9月4日").replace(
            "3歳C1二", "コスモス賞C2一"
        )
        _, later = ks.load("horse", HID)
        self.assertEqual(later[0][0]["race_id"], "20260904XQP3K7JC")
        self.assertEqual(request.call_count, 3)

    def test_unlinked_start_without_date(self, request):
        request.return_value = fixture("horse").replace("2025年10月5日", "")
        _, starts = ks.load("horse", HID)
        race, row = starts[0]
        self.assertIsNone(race["race_id"])
        self.assertIsNone(row["race_id"])

    def test_synthetic_id_cannot_request_jra_pages(self, request):
        for kind in ("entry", "result", "odds"):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                ks.load(kind, "20260522XLW5Q23W")
        request.assert_not_called()

    def test_history_skips_only_transfers(self, request):
        html = fixture("horse")
        request.return_value = html
        expected = ks.load("horse", HID)
        transfer = (
            '<tr><td class="date">2022年10月14日</td><td></td>'
            '<td class="move">JRAへ転入</td>' + "<td></td>" * 11 + "</tr>"
        )
        outbound = transfer.replace("JRAへ転入", "JRAより転出").replace(
            "2022年10月14日", "2021年9月16日"
        )
        request.return_value = html.replace("<tbody>", "<tbody>" + transfer).replace(
            "</tbody>", outbound + "</tbody>"
        )
        self.assertEqual(ks.load("horse", HID), expected)
        for invalid in (
            transfer.replace("JRAへ転入", "不明な行"),
            transfer.replace("JRAへ転入", '<a href="#">JRAへ転入</a>'),
            transfer.replace("<td></td>", "<td>名古</td>", 1),
        ):
            with self.subTest(row=invalid), self.assertRaises(ks.ParseError):
                request.return_value = html.replace("<tbody>", "<tbody>" + invalid)
                ks.load("horse", HID)

    def test_history_without_opponent_column(self, request):
        request.return_value = fixture("horse")
        original = ks.load("horse", HID)
        doc = BeautifulSoup(request.return_value, "html.parser")
        for cell in doc.select("#race_unit th.horse, #race_unit td.horse"):
            cell.decompose()
        request.return_value = str(doc)
        self.assertEqual(ks.load("horse", HID), original)

    def test_history_header_mapping(self, request):
        request.return_value = fixture("horse")
        original = ks.load("horse", HID)
        doc = BeautifulSoup(request.return_value, "html.parser")
        for row in doc.select("#race_unit tr"):
            cells = row.find_all(["td", "th"])
            cells[6].insert_before(cells[7].extract())
            row.insert(0, doc.new_tag("th" if row.th else "td"))
        request.return_value = str(doc)
        self.assertEqual(ks.load("horse", HID), original)
        for name in ("unrecognized", "place"):
            request.return_value = str(doc).replace('class="pop"', f'class="{name}"')
            with self.assertRaisesRegex(ks.ParseError, f"horse.*{HID}.*pop"):
                ks.load("horse", HID)

    def test_entry_weight_structure(self, request):
        request.return_value = fixture("entry").replace('class="cell weight"', 'class="cell body_mass"')
        with self.assertRaisesRegex(ks.ParseError, f"entry.*{RID}.*weight"):
            ks.load("entry", RID)

    def test_result_structure_changes(self, request):
        for old, new, detail in [
            ('class="h_weight"', 'class="horse_weight"', "h_weight"),
            ('td class="h_weight"', 'td class="other"', "h_weight"),
            ('class="refund_area"', 'class="new_area"', "payout"),
        ]:
            request.return_value = fixture("result").replace(old, new)
            with (
                self.subTest(old=old),
                self.assertRaisesRegex(ks.ParseError, f"result.*{RID}.*{detail}"),
            ):
                ks.load("result", RID)

    def test_unpublished_result_fields(self, request):
        doc = BeautifulSoup(fixture("result"), "html.parser")
        for cell in doc.select("td.h_weight"):
            cell.clear()
        request.return_value = str(doc)
        self.assertIsNone(ks.load("result", RID)[1][0]["weight"])
        for node in doc.select(".h_weight,.refund_area"):
            node.decompose()
        request.return_value = str(doc)
        race, runners = ks.load("result", RID)
        self.assertIsNone(race["payouts"])
        self.assertIsNone(runners[0]["weight"])

    def test_invalid_history_structure(self, request):
        for selector in ("thead .pop", "tbody td.race", "tbody tr"):
            doc = BeautifulSoup(fixture("horse"), "html.parser")
            for node in doc.select(selector):
                node.decompose()
            request.return_value = str(doc)
            with self.subTest(selector=selector), self.assertRaisesRegex(ks.ParseError, f"horse.*{HID}"):
                ks.load("horse", HID)

    def test_unraced_horse_with_no_data_table(self, request):
        request.return_value = fixture("horse")
        profile, _ = ks.load("horse", HID)
        doc = BeautifulSoup(request.return_value, "html.parser")
        table = doc.select_one("#race_unit .race_detail table")
        table.thead.decompose()
        notice = """<tbody><tr><td><div class="caution no_data">
            <p><strong>該当するデータがありません。</strong></p>
        </div></td></tr></tbody>"""
        table.tbody.replace_with(BeautifulSoup(notice, "html.parser").tbody)
        html = str(doc)
        request.return_value = html
        self.assertEqual(ks.load("horse", HID), (profile, []))

        for invalid in (
            html.replace("no_data", "unknown"),
            html.replace("該当するデータがありません。", "読み込みに失敗しました。"),
            html.replace("</tbody>", "<tr><td>東京優駿</td></tr></tbody>"),
        ):
            request.return_value = invalid
            with self.assertRaisesRegex(ks.ParseError, "history columns"):
                ks.load("horse", HID)

    def test_missing_history(self, request):
        request.return_value = fixture("horse").replace('id="race_unit"', 'id="other"')
        with self.assertRaises(ks.ParseError):
            ks.load("horse", HID)
        request.return_value = request.return_value.replace("出走レース", "未出走")
        self.assertEqual(ks.load("horse", HID)[1], [])

    def test_wrong_pages(self, request):
        for kind, entity, body in [
            ("entry", RID, fixture("result")),
            ("result", RID[:-1] + "2", fixture("result")),
            ("result", RID, fixture("result").replace("3コーナー", "?コーナー")),
            ("horse", HID, fixture("horse").replace("20250601/", "20250602/")),
            ("horse", HID, fixture("horse").replace("競走馬情報", "別ページ")),
            ("horse", HID, fixture("horse").replace("生年月日", "?")),
            ("horse", HID, fixture("horse").replace('class="race"', 'class="changed"')),
            ("horse", HID, fixture("horse").replace("pw01sde", "new")),
            ("horse", HID, "<title>エラー</title>"),
        ]:
            with self.subTest(kind=kind), self.assertRaises(ks.ParseError):
                request.return_value = body
                ks.load(kind, entity)
        request.return_value = "<title>レース結果</title>成績が確定していません"
        with self.assertRaises(ks.DataNotFoundError) as cm:
            ks.load("result", RID)
        self.assertEqual((cm.exception.data_type, cm.exception.entity_id), ("result", RID))
