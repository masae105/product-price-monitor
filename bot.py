import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from excel import save_excel
from filter import filter_products
from product_history import (
    get_db_connection,
    get_latest_price,
    save_product_history,
)
from rakuten import search_rakuten
from slack import create_notification_blocks, create_notification_message, send_slack

logger = logging.getLogger(__name__)


def _search_and_prepare(keyword, include_keyword=False):
    df = search_rakuten(keyword)

    if df.empty:
        return df, len(df)

    df = filter_products(df, keyword)

    logger.info("フィルター後件数：%s件", len(df))
    if df.empty:
        return df, len(df)

    df = df.copy()

    df["価格"] = (
        df["価格"].astype(str)
        .str.replace(",", "", regex=False)
    )

    df["価格"] = pd.to_numeric(df["価格"], errors="coerce")
    df = df.dropna(subset=["価格"])
    df = df.sort_values("価格").reset_index(drop=True)
    df["価格"] = df["価格"].astype(int)

    if include_keyword:
        df["検索キーワード"] = keyword

    return df, len(df)


def _check_price_history(df, keyword):
    new_items = []
    price_down_items = []

    with get_db_connection() as conn:
        for _, row in df.iterrows():
            item_code = row["ASIN"]
            current_price = row["価格"]
            previous_price = get_latest_price(conn, item_code)

            if previous_price is None:
                new_items.append(row)
            elif previous_price > 0 and current_price < previous_price:
                price_down_items.append({
                    "商品名": row["商品名"],
                    "商品URL": row["商品URL"],
                    "前回価格": previous_price,
                    "今回価格": current_price,
                    "値下げ額": previous_price - current_price,
                })

            history_keyword = row.get("検索キーワード", keyword)
            save_product_history(
                conn,
                history_keyword,
                item_code,
                row["商品名"],
                current_price,
                row["商品URL"],
            )

        conn.commit()

    new_df = pd.DataFrame(new_items, columns=df.columns)
    return new_df, price_down_items


def run_search(keyword):
    datetime.now(ZoneInfo("Asia/Tokyo"))

    df, total_count = _search_and_prepare(keyword)

    if df.empty:
        return df

    new_df, price_down_items = _check_price_history(df, keyword)

    save_excel(df)

    if not new_df.empty or price_down_items:
        message = create_notification_message(
            new_df,
            price_down_items
        )
        blocks = create_notification_blocks(new_df, price_down_items)
        send_slack(message, blocks=blocks)

    datetime.now(ZoneInfo("Asia/Tokyo"))

    return df


def run_search_keywords(
    keywords,
    notification_settings=None,
    monitor_result=None,
    export_excel=True,
):
    start_time = datetime.now(ZoneInfo("Asia/Tokyo"))

    results = []
    total_count = 0

    for keyword in keywords:
        df, count = _search_and_prepare(
            keyword,
            include_keyword=True
        )
        total_count += count

        if not df.empty:
            results.append(df)

    if monitor_result is not None:
        monitor_result["total_count"] = total_count

    if not results:
        if notification_settings is not None:
            logger.info("取得件数: 0")
            logger.info("新商品: 0")
            logger.info("値下げ: 0")
            logger.info("Slack通知: なし")
        if monitor_result is not None:
            monitor_result["new_count"] = 0
            monitor_result["price_down_count"] = 0
            monitor_result["slack_status"] = "なし"
        logger.info(
            "処理時間: %.2f秒",
            (datetime.now(ZoneInfo("Asia/Tokyo")) - start_time).total_seconds(),
        )
        return pd.DataFrame()

    df = (
        pd.concat(results, ignore_index=True)
        .drop_duplicates(subset=["ASIN"], keep="first")
        .reset_index(drop=True)
    )

    new_df, price_down_items = _check_price_history(df, "、".join(keywords))

    if export_excel:
        save_excel(df)

    if notification_settings is not None:
        if notification_settings.get("notify_new_items") is False:
            new_df = new_df.iloc[0:0]

        if notification_settings.get("notify_price_drops") is False:
            price_down_items = []
        else:
            min_amount = notification_settings.get("min_price_drop_amount") or 0
            min_percent = notification_settings.get("min_price_drop_percent") or 0
            price_down_items = [
                item for item in price_down_items
                if (
                    min_amount <= 0
                    or item["値下げ額"] >= min_amount
                )
                and (
                    min_percent <= 0
                    or (
                        item["前回価格"] > 0
                        and item["値下げ額"] / item["前回価格"] * 100 >= min_percent
                    )
                )
            ]

    if monitor_result is not None:
        monitor_result["new_count"] = len(new_df)
        monitor_result["price_down_count"] = len(price_down_items)

    if notification_settings is not None:
        logger.info("取得件数: %s", total_count)
        logger.info("新商品: %s", len(new_df))
        logger.info("値下げ: %s", len(price_down_items))

    should_notify = bool(not new_df.empty or price_down_items)
    if notification_settings is not None:
        should_notify = should_notify or (
            notification_settings.get("notify_no_change") is True
        )

    slack_success = None
    if should_notify:
        message = create_notification_message(
            new_df,
            price_down_items
        )
        blocks = create_notification_blocks(new_df, price_down_items)
        slack_success = send_slack(message, blocks=blocks)

    if notification_settings is not None:
        if slack_success is None:
            slack_status = "なし"
        elif slack_success:
            slack_status = "送信"
        else:
            slack_status = "失敗"
        logger.info("Slack通知: %s", slack_status)
        if monitor_result is not None:
            monitor_result["slack_status"] = slack_status

    logger.info(
        "処理時間: %.2f秒",
        (datetime.now(ZoneInfo("Asia/Tokyo")) - start_time).total_seconds(),
    )

    return df