import os
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd
import requests

import bot
import rakuten


class SearchRakutenTest(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(
            os.environ,
            {
                "RAKUTEN_APPLICATION_ID": "application-id",
                "RAKUTEN_ACCESS_KEY": "access-key",
            },
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_retries_server_error_with_exponential_backoff(self):
        retry_response = MagicMock(status_code=503)
        success_response = MagicMock(status_code=200)
        success_response.json.return_value = {"Items": []}

        with patch(
            "rakuten.requests.get",
            side_effect=[retry_response, success_response],
        ) as mock_get, patch("rakuten.time.sleep") as mock_sleep:
            result = rakuten.search_rakuten("テスト")

        self.assertTrue(result.empty)
        self.assertEqual(mock_get.call_count, 2)
        mock_sleep.assert_called_once_with(2)

    def test_retries_request_exception(self):
        success_response = MagicMock(status_code=200)
        success_response.json.return_value = {"Items": []}

        with patch(
            "rakuten.requests.get",
            side_effect=[requests.Timeout(), success_response],
        ) as mock_get, patch("rakuten.time.sleep") as mock_sleep:
            result = rakuten.search_rakuten("テスト")

        self.assertTrue(result.empty)
        self.assertEqual(mock_get.call_count, 2)
        mock_sleep.assert_called_once_with(2)

    def test_raises_when_response_is_none(self):
        with patch("rakuten.requests.get", return_value=None):
            with self.assertRaises(RuntimeError):
                rakuten.search_rakuten("テスト")

    def test_validates_payload_and_skips_non_dict_items(self):
        invalid_payload_response = MagicMock(status_code=200)
        invalid_payload_response.json.return_value = []
        with patch("rakuten.requests.get", return_value=invalid_payload_response):
            with self.assertRaises(ValueError):
                rakuten.search_rakuten("テスト")

        valid_payload_response = MagicMock(status_code=200)
        valid_payload_response.json.return_value = {
            "Items": [
                "invalid item",
                {"itemCode": "R001", "itemName": "商品", "itemPrice": 100},
            ]
        }
        with patch("rakuten.requests.get", return_value=valid_payload_response):
            result = rakuten.search_rakuten("テスト")

        self.assertEqual(result["ASIN"].tolist(), ["R001"])


class BotRobustnessTest(unittest.TestCase):
    def test_search_and_prepare_handles_empty_result_before_filtering(self):
        with patch("bot.search_rakuten", return_value=pd.DataFrame()) as mock_search, \
                patch("bot.filter_products") as mock_filter:
            result, count = bot._search_and_prepare("テスト")

        self.assertTrue(result.empty)
        self.assertEqual(count, 0)
        mock_search.assert_called_once_with("テスト")
        mock_filter.assert_not_called()

    def test_search_and_prepare_copies_before_cleaning_prices(self):
        source = pd.DataFrame(
            [
                {"商品名": "テスト商品A", "価格": "1,200", "商品URL": "a", "ASIN": "A"},
                {"商品名": "テスト商品B", "価格": None, "商品URL": "b", "ASIN": "B"},
                {"商品名": "テスト商品C", "価格": "800", "商品URL": "c", "ASIN": "C"},
            ]
        )
        filtered_view = source.iloc[[0, 1, 2]]

        with patch("bot.search_rakuten", return_value=source), \
                patch("bot.filter_products", return_value=filtered_view):
            result, count = bot._search_and_prepare("テスト")

        self.assertEqual(count, 2)
        self.assertEqual(result["ASIN"].tolist(), ["C", "A"])
        self.assertEqual(result["価格"].tolist(), [800, 1200])
        self.assertEqual(source.loc[0, "価格"], "1,200")
        self.assertIn("ASIN", result.columns)

    def test_zero_previous_price_is_not_a_price_drop(self):
        connection = MagicMock()
        connection_context = MagicMock()
        connection_context.__enter__.return_value = connection
        products = pd.DataFrame(
            [{
                "ASIN": "R001",
                "商品名": "商品",
                "価格": 100,
                "商品URL": "https://example.com/product",
            }]
        )

        with patch("bot.get_db_connection", return_value=connection_context), \
                patch("bot.get_latest_price", return_value=0), \
                patch("bot.save_product_history"):
            new_products, price_down_items = bot._check_price_history(
                products,
                "テスト",
            )

        self.assertTrue(new_products.empty)
        self.assertEqual(price_down_items, [])

    def test_deduplicates_asin_and_can_skip_excel_export(self):
        products = pd.DataFrame(
            [{
                "商品名": "商品",
                "価格": 100,
                "商品URL": "https://example.com/product",
                "ASIN": "R001",
                "ページ": 1,
                "検索キーワード": "テスト",
            }]
        )
        empty_new_products = pd.DataFrame(columns=products.columns)
        zero_base_price_item = {
            "商品名": "商品",
            "商品URL": "https://example.com/product",
            "前回価格": 0,
            "今回価格": 100,
            "値下げ額": 10,
        }

        with patch(
            "bot._search_and_prepare",
            side_effect=[(products, 1), (products, 1)],
        ), patch("bot._check_price_history", return_value=(
            empty_new_products,
            [zero_base_price_item],
        )) as mock_check_history, patch("bot.save_excel") as mock_save_excel, \
                patch("bot.send_slack") as mock_send_slack:
            result = bot.run_search_keywords(
                ["テスト", "別キーワード"],
                {
                    "notify_new_items": True,
                    "notify_price_drops": True,
                    "notify_no_change": False,
                    "min_price_drop_amount": 0,
                    "min_price_drop_percent": 10,
                },
                export_excel=False,
            )

        self.assertEqual(result["ASIN"].tolist(), ["R001"])
        checked_products = mock_check_history.call_args.args[0]
        self.assertEqual(checked_products["ASIN"].tolist(), ["R001"])
        mock_save_excel.assert_not_called()
        mock_send_slack.assert_not_called()


if __name__ == "__main__":
    unittest.main()
