import sqlite3
import unittest
import keibascraper
from unittest.mock import patch


class TestHelperSQL(unittest.TestCase):

    @patch('keibascraper.helper.load_config')
    def test_create_table_sql(self, mock_load_config):
        # モックされたJSONデータ
        mock_load_config.return_value = {
            "columns": [
                {"col_name": "bracket", "var_type": "integer"},
                {"col_name": "horse_number", "var_type": "integer"},
                {"col_name": "horse_name", "var_type": "text"},
                {"col_name": "id", "var_type": "text"},

            ]
        }

        # テスト実行
        result = keibascraper.create_table_sql("entry")

        # 期待されるSQL
        expected_sql = (
            "CREATE TABLE IF NOT EXISTS entry ("
            "bracket integer, "
            "horse_number integer, "
            "horse_name text, "
            "id text PRIMARY KEY);"            
        )

        # 検証
        self.assertEqual(result, expected_sql)

    def test_indexes_are_distinct_and_idempotent_in_one_database(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        for table in ("entry", "result", "history"):
            db.execute(keibascraper.create_table_sql(table))
            for _ in range(2):
                db.executescript(keibascraper.create_index_sql(table))
            indexes = {
                row[1]: [col[2] for col in db.execute(f"PRAGMA index_info({row[1]})")]
                for row in db.execute(f"PRAGMA index_list({table})") if row[3] == "c"
            }
            with self.subTest(table=table):
                self.assertEqual(indexes, {
                    f"idx_{table}_race_id": ["race_id"],
                    f"idx_{table}_horse_id": ["horse_id"],
                })

    def test_odds_has_no_extra_indexes(self):
        self.assertEqual(keibascraper.create_index_sql("odds"), "")

    def test_create_index_sql_invalid_type(self):
        # 無効なデータタイプのテスト
        with self.assertRaises(ValueError) as context:
            keibascraper.create_index_sql("invalid_type")

        # エラーメッセージを確認
        self.assertEqual(str(context.exception), "Unexpected data type: invalid_type")

if __name__ == "__main__":
    unittest.main()
