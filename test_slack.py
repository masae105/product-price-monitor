import unittest
from unittest.mock import patch

import pandas as pd
import requests

import slack


class SendSlackTest(unittest.TestCase):
    @patch("slack.requests.post")
    @patch("slack.SLACK_WEBHOOK_URL", "https://hooks.example.com/test")
    def test_sends_message_with_timeout(self, mock_post):
        mock_post.return_value.status_code = 200

        result = slack.send_slack("通知メッセージ")

        self.assertTrue(result)
        mock_post.assert_called_once()
        self.assertEqual(
            mock_post.call_args.args[0],
            "https://hooks.example.com/test",
        )
        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["text"], "通知メッセージ")
        self.assertEqual(payload["blocks"][0]["type"], "header")
        self.assertIn("divider", [block["type"] for block in payload["blocks"]])
        self.assertIn("section", [block["type"] for block in payload["blocks"]])
        self.assertEqual(
            mock_post.call_args.kwargs["timeout"],
            slack.SLACK_TIMEOUT_SEC,
        )

    @patch("slack.requests.post")
    @patch("slack.SLACK_WEBHOOK_URL", "https://hooks.example.com/test")
    def test_returns_false_for_http_error(self, mock_post):
        mock_post.return_value.status_code = 500

        self.assertFalse(slack.send_slack("通知メッセージ"))
        mock_post.assert_called_once()

    @patch("slack.requests.post", side_effect=requests.Timeout)
    @patch("slack.SLACK_WEBHOOK_URL", "https://hooks.example.com/test")
    def test_returns_false_on_timeout(self, mock_post):
        self.assertFalse(slack.send_slack("通知メッセージ"))
        mock_post.assert_called_once()

    @patch("slack.requests.post")
    @patch("slack.SLACK_WEBHOOK_URL", None)
    def test_skips_sending_without_webhook_url(self, mock_post):
        self.assertFalse(slack.send_slack("通知メッセージ"))
        mock_post.assert_not_called()


class CreateNotificationMessageTest(unittest.TestCase):
    def test_message_when_there_are_no_changes(self):
        message = slack.create_notification_message(
            pd.DataFrame(),
            [],
        )

        self.assertIn(
            "ℹ️ 今回の監視では新商品・値下げ商品はありませんでした。",
            message,
        )

    def test_new_product_numbers_are_sequential_with_nonconsecutive_index(self):
        new_products = pd.DataFrame(
            [
                {"商品名": "新商品A", "価格": 1200, "商品URL": "https://example.com/a"},
                {"商品名": "新商品B", "価格": 2400, "商品URL": "https://example.com/b"},
            ],
            index=[3, 8],
        )

        message = slack.create_notification_message(new_products, [])

        self.assertIn("1. 新商品A", message)
        self.assertIn("2. 新商品B", message)
        self.assertNotIn("4. 新商品A", message)
        self.assertNotIn("9. 新商品B", message)

    def test_each_section_is_limited_to_ten_with_overflow_notice(self):
        new_products = pd.DataFrame(
            [
                {
                    "商品名": f"新商品{i}",
                    "価格": i * 100,
                    "商品URL": f"https://example.com/new/{i}",
                }
                for i in range(1, 13)
            ]
        )
        price_down_items = [
            {
                "商品名": f"値下げ商品{i}",
                "前回価格": i * 1000,
                "今回価格": i * 900,
                "値下げ額": i * 100,
                "商品URL": f"https://example.com/down/{i}",
            }
            for i in range(1, 13)
        ]

        message = slack.create_notification_message(new_products, price_down_items)

        for i in range(1, 11):
            self.assertIn(f"{i}. 新商品{i}", message)
            self.assertIn(f"{i}. 値下げ商品{i}", message)
        self.assertNotIn("新商品11", message)
        self.assertNotIn("値下げ商品11", message)
        self.assertIn("※ 他 2 件の新商品があります", message)
        self.assertIn("※ 他 2 件の値下げ商品があります", message)

    def test_blocks_limit_each_product_section_to_ten_items(self):
        new_products = pd.DataFrame(
            [
                {
                    "商品名": f"新商品{i}",
                    "価格": i * 100,
                    "商品URL": f"https://example.com/new/{i}",
                }
                for i in range(1, 13)
            ]
        )
        price_down_items = [
            {
                "商品名": f"値下げ商品{i}",
                "前回価格": i * 1000,
                "今回価格": i * 900,
                "値下げ額": i * 100,
                "商品URL": f"https://example.com/down/{i}",
            }
            for i in range(1, 13)
        ]

        blocks = slack.create_notification_blocks(new_products, price_down_items)
        section_texts = [
            block["text"]["text"]
            for block in blocks
            if block["type"] == "section"
        ]

        self.assertEqual(
            sum("https://example.com/new/" in text for text in section_texts),
            10,
        )
        self.assertEqual(
            sum("https://example.com/down/" in text for text in section_texts),
            10,
        )
        self.assertTrue(any("他 2 件の新商品" in text for text in section_texts))
        self.assertTrue(any("他 2 件の値下げ商品" in text for text in section_texts))

    def test_blocks_escape_product_name_and_show_price_drop_rate(self):
        new_products = pd.DataFrame(
            [{
                "商品名": "Tea & <Coffee>",
                "価格": 1200,
                "商品URL": "https://example.com/new",
            }]
        )
        price_down_items = [{
            "商品名": "Tea & <Coffee>",
            "商品URL": "https://example.com/item",
            "前回価格": 5000,
            "今回価格": 4500,
            "値下げ額": 500,
        }]

        blocks = slack.create_notification_blocks(new_products, price_down_items)
        section_texts = [
            block["text"]["text"]
            for block in blocks
            if block["type"] == "section"
        ]

        self.assertTrue(
            any(
                "<https://example.com/new|Tea &amp; &lt;Coffee&gt;>" in text
                for text in section_texts
            )
        )
        self.assertTrue(
            any(
                "<https://example.com/item|Tea &amp; &lt;Coffee&gt;>" in text
                for text in section_texts
            )
        )
        self.assertTrue(
            any(
                "5,000円 → 4,500円" in text
                and "値下げ率：10.0%" in text
                for text in section_texts
            )
        )


if __name__ == "__main__":
    unittest.main()
