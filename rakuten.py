import logging
import os
import time

import pandas as pd
import requests
from dotenv import load_dotenv

load_dotenv()

ENDPOINT = "https://openapi.rakuten.co.jp/ichibams/api/IchibaItem/Search/20260701"
RESULT_COLUMNS = ["商品名", "価格", "商品URL", "ASIN", "ページ"]
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_RETRIES = 3

logger = logging.getLogger(__name__)


def search_rakuten(keyword):
    application_id = os.getenv("RAKUTEN_APPLICATION_ID")
    access_key = os.getenv("RAKUTEN_ACCESS_KEY")

    if not application_id or not access_key:
        raise RuntimeError(
            "RAKUTEN_APPLICATION_ID and RAKUTEN_ACCESS_KEY must be set"
        )

    params = {
        "applicationId": application_id,
        "keyword": keyword,
        "format": "json",
        "formatVersion": 2,
    }
    headers = {"accessKey": access_key}

    response = None
    last_error = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = requests.get(
                ENDPOINT,
                params=params,
                headers=headers,
                timeout=10,
            )
        except requests.RequestException as exc:
            last_error = exc
            logger.warning(
                "楽天APIリクエスト失敗（%s/%s）: %s",
                attempt + 1,
                MAX_RETRIES + 1,
                type(exc).__name__,
            )
            if attempt < MAX_RETRIES:
                time.sleep(2 ** (attempt + 1))
            continue

        if response is None:
            break

        if response.status_code not in RETRYABLE_STATUS_CODES:
            break

        logger.warning(
            "楽天API一時エラー（HTTP %s、%s/%s）",
            response.status_code,
            attempt + 1,
            MAX_RETRIES + 1,
        )
        if attempt < MAX_RETRIES:
            time.sleep(2 ** (attempt + 1))

    if response is None:
        if last_error is not None:
            raise last_error
        raise RuntimeError("楽天APIからレスポンスを取得できませんでした")

    response.raise_for_status()

    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("楽天APIのレスポンスJSONはオブジェクトである必要があります")

    products = []
    for item in payload.get("Items", []):
        if not isinstance(item, dict):
            continue

        item_code = item.get("itemCode")
        if not item_code:
            continue

        products.append(
            {
                "商品名": item.get("itemName"),
                "価格": item.get("itemPrice"),
                "商品URL": item.get("itemUrl"),
                "ASIN": item_code,
                "ページ": 1,
            }
        )

    results = pd.DataFrame(products, columns=RESULT_COLUMNS)
    results["価格"] = pd.to_numeric(results["価格"], errors="coerce")
    return results
