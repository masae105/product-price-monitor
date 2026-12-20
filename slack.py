import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from config import SLACK_WEBHOOK_URL

logger = logging.getLogger(__name__)
JST = ZoneInfo("Asia/Tokyo")
SLACK_TIMEOUT_SEC = 10
MAX_ITEMS_PER_SECTION = 10
MAX_BLOCK_TEXT_LENGTH = 3000


def _header_block(text):
    return {
        "type": "header",
        "text": {
            "type": "plain_text",
            "text": text,
            "emoji": True,
        },
    }


def _section_block(text, text_type="mrkdwn"):
    return {
        "type": "section",
        "text": {
            "type": text_type,
            "text": text,
        },
    }


def _base_blocks(title):
    return [
        _header_block(title),
        {"type": "divider"},
    ]


def _escape_mrkdwn(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _format_product_name(name, url):
    escaped_name = _escape_mrkdwn(name)
    if url:
        return f"<{url}|{escaped_name}>"
    return escaped_name


def _plain_text_blocks(message):
    blocks = _base_blocks("通知")
    text = message or " "
    for offset in range(0, len(text), MAX_BLOCK_TEXT_LENGTH):
        if len(blocks) >= 49:
            break
        blocks.append(
            _section_block(
                text[offset:offset + MAX_BLOCK_TEXT_LENGTH],
                text_type="plain_text",
            )
        )
    return blocks


def send_slack(message: str, blocks=None) -> bool:
    if not SLACK_WEBHOOK_URL:
        logger.warning("SLACK_WEBHOOK_URL が未設定のため送信をスキップしました")
        return False

    payload = {
        "text": message,
        "blocks": blocks if blocks is not None else _plain_text_blocks(message),
    }

    try:
        response = requests.post(
            SLACK_WEBHOOK_URL,
            json=payload,
            timeout=SLACK_TIMEOUT_SEC,
        )
    except requests.RequestException as exc:
        logger.warning("Slack送信エラー: %s", type(exc).__name__)
        return False

    if response.status_code == 200:
        logger.info("Slack通知成功")
        return True

    logger.warning("Slack通知失敗: HTTP %s", response.status_code)
    return False


def send_result_notification(df) -> bool:
    if df.empty:
        return False

    lowest = df.iloc[0]
    message = (
        "🏆 最安値商品\n\n"
        f"1. {lowest['商品名']}\n"
        f"価格：{int(lowest['価格']):,}円\n"
        f"URL：\n{lowest['商品URL']}\n"
    )
    blocks = _base_blocks("最安値商品")
    blocks.append(
        _section_block(
            f"{_format_product_name(lowest['商品名'], lowest['商品URL'])}\n"
            f"💰 {int(lowest['価格']):,}円"
        )
    )
    return send_slack(message, blocks=blocks)


def create_notification_message(new_df, price_down_items) -> str:
    lines = ["🛒 楽天商品検索通知", ""]

    has_new = not new_df.empty
    has_price_down = bool(price_down_items)

    if not has_new and not has_price_down:
        lines.append("ℹ️ 今回の監視では新商品・値下げ商品はありませんでした。")
        lines.append("")

    if has_new:
        lines.append("🆕 新商品")
        lines.append("--------------------")
        for idx, (_, row) in enumerate(
            new_df.head(MAX_ITEMS_PER_SECTION).iterrows(), start=1
        ):
            lines.append(
                f"{idx}. {row['商品名']}\n\n"
                f"💰 {int(row['価格']):,}円\n\n"
                f"🔗 {row['商品URL']}\n"
                "--------------------"
            )
        if len(new_df) > MAX_ITEMS_PER_SECTION:
            lines.append(f"※ 他 {len(new_df) - MAX_ITEMS_PER_SECTION} 件の新商品があります")
        lines.append("")

    if has_price_down:
        lines.append("📉 値下げ商品")
        lines.append("--------------------")
        for idx, item in enumerate(
            price_down_items[:MAX_ITEMS_PER_SECTION], start=1
        ):
            lines.append(
                f"{idx}. {item['商品名']}\n\n"
                f"💰 {int(item['前回価格']):,}円\n"
                f"⬇️ {int(item['今回価格']):,}円\n\n"
                f"🔥 {int(item['値下げ額']):,}円値下げ\n\n"
                f"🔗 {item['商品URL']}\n"
                "--------------------"
            )
        if len(price_down_items) > MAX_ITEMS_PER_SECTION:
            lines.append(
                f"※ 他 {len(price_down_items) - MAX_ITEMS_PER_SECTION} 件の値下げ商品があります"
            )
        lines.append("")

    finish_time = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    lines.append(f"⏰ 完了時刻：{finish_time}")
    return "\n".join(lines)


def create_notification_blocks(new_df, price_down_items):
    blocks = _base_blocks("楽天商品検索通知")

    has_new = not new_df.empty
    has_price_down = bool(price_down_items)

    if not has_new and not has_price_down:
        blocks.append(
            _section_block(
                "ℹ️ 今回の監視では新商品・値下げ商品はありませんでした。"
            )
        )

    if has_new:
        if has_price_down:
            blocks.append({"type": "divider"})
        blocks.append(_section_block("*🆕 新商品*"))
        for _, row in new_df.head(MAX_ITEMS_PER_SECTION).iterrows():
            blocks.append(
                _section_block(
                    f"{_format_product_name(row['商品名'], row['商品URL'])}\n"
                    f"💰 {int(row['価格']):,}円"
                )
            )
        if len(new_df) > MAX_ITEMS_PER_SECTION:
            blocks.append(
                _section_block(
                    f"※ 他 {len(new_df) - MAX_ITEMS_PER_SECTION} 件の新商品があります"
                )
            )

    if has_price_down:
        if has_new:
            blocks.append({"type": "divider"})
        blocks.append(_section_block("*📉 値下げ商品*"))
        for item in price_down_items[:MAX_ITEMS_PER_SECTION]:
            previous_price = int(item["前回価格"])
            current_price = int(item["今回価格"])
            discount_amount = int(item["値下げ額"])
            if previous_price > 0:
                discount_percent = f"{discount_amount / previous_price * 100:.1f}%"
            else:
                discount_percent = "算出不可"
            blocks.append(
                _section_block(
                    f"{_format_product_name(item['商品名'], item['商品URL'])}\n"
                    f"💰 {previous_price:,}円 → {current_price:,}円\n"
                    f"🔥 値下げ額：{discount_amount:,}円 / "
                    f"値下げ率：{discount_percent}"
                )
            )
        if len(price_down_items) > MAX_ITEMS_PER_SECTION:
            blocks.append(
                _section_block(
                    "※ 他 "
                    f"{len(price_down_items) - MAX_ITEMS_PER_SECTION} 件の値下げ商品があります"
                )
            )

    finish_time = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    blocks.append(
        {
            "type": "context",
            "elements": [
                {
                    "type": "plain_text",
                    "text": f"⏰ 完了時刻：{finish_time}",
                    "emoji": True,
                }
            ],
        }
    )
    return blocks


if __name__ == "__main__":
    send_slack("楽天商品検索Bot テスト通知")