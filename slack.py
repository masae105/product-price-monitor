import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from config import SLACK_WEBHOOK_URL

logger = logging.getLogger(__name__)
JST = ZoneInfo("Asia/Tokyo")
SLACK_TIMEOUT_SEC = 10
MAX_ITEMS_PER_SECTION = 10


def send_slack(message: str) -> bool:
    if not SLACK_WEBHOOK_URL:
        logger.warning("SLACK_WEBHOOK_URL が未設定のため送信をスキップしました")
        return False

    payload = {"text": message}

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
    return send_slack(message)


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


if __name__ == "__main__":
    send_slack("楽天商品検索Bot テスト通知")