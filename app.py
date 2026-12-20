import math
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import psycopg
from dotenv import load_dotenv
from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFProtect
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from werkzeug.security import check_password_hash

from bot import run_search_keywords

load_dotenv(dotenv_path=".env")

app = Flask(__name__)
secret_key = os.getenv("SECRET_KEY")
if not secret_key:
    raise RuntimeError("SECRET_KEY environment variable is required")
app.config["SECRET_KEY"] = secret_key
csrf = CSRFProtect(app)

SCHEDULER_SERVICE_ACCOUNT = (
    os.getenv("SCHEDULER_SERVICE_ACCOUNT", "")
)
CLOUD_SQL_CONNECTION_NAME = os.getenv("CLOUD_SQL_CONNECTION_NAME", "")

def verify_scheduler_token():
    if not SCHEDULER_SERVICE_ACCOUNT:
        return False

    auth_header = request.headers.get("Authorization", "")

    if not auth_header.startswith("Bearer "):
        return False

    token = auth_header.split("Bearer ", 1)[1]

    try:
        claims = id_token.verify_oauth2_token(
            token,
            google_requests.Request(),
        )
    except ValueError:
        return False

    return claims.get("email") == SCHEDULER_SERVICE_ACCOUNT

def get_db_connection():
    db_host = os.getenv("DB_HOST")

    if os.getenv("K_SERVICE") and CLOUD_SQL_CONNECTION_NAME:
        db_host = f"/cloudsql/{CLOUD_SQL_CONNECTION_NAME}"

    return psycopg.connect(
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        host=db_host,
        port=os.getenv("DB_PORT"),
    )


@app.route("/healthz", methods=["GET"])
def healthz():
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        return jsonify(status="ok"), 200
    except Exception:
        app.logger.exception("ヘルスチェック失敗")
        return jsonify(status="error"), 500


@app.route("/login", methods=["GET", "POST"])
def login():
    message = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = None

        if username and password:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id, password_hash FROM users "
                        "WHERE username = %s",
                        (username,),
                    )
                    user = cur.fetchone()

        if user and check_password_hash(user[1], password):
            session.clear()
            session["user_id"] = user[0]
            return redirect(url_for("index"))

        message = "ユーザー名またはパスワードが違います"

    return render_template("login.html", message=message)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.before_request
def require_login():
    if request.endpoint in {"login", "static", "run_monitor_api", "healthz"}:
        return

    if "user_id" not in session:
        return redirect(url_for("login"))


def get_notification_settings():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT notify_new_items, notify_price_drops, notify_no_change, "
                "min_price_drop_amount, min_price_drop_percent "
                "FROM notification_settings WHERE id = 1"
            )
            row = cur.fetchone()

    return {
        "notify_new_items": row[0] if row else None,
        "notify_price_drops": row[1] if row else None,
        "notify_no_change": row[2] if row else None,
        "min_price_drop_amount": row[3] if row else None,
        "min_price_drop_percent": row[4] if row else None,
    }


def update_notification_settings(
    notify_new_items,
    notify_price_drops,
    notify_no_change,
    min_price_drop_amount,
    min_price_drop_percent,
):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE notification_settings "
                "SET notify_new_items = %s, "
                "notify_price_drops = %s, "
                "notify_no_change = %s, "
                "min_price_drop_amount = %s, "
                "min_price_drop_percent = %s "
                "WHERE id = 1",
                (
                    notify_new_items,
                    notify_price_drops,
                    notify_no_change,
                    min_price_drop_amount,
                    min_price_drop_percent,
                ),
            )
        conn.commit()


def save_search_history(keyword, result_count):
    searched_at = datetime.now(ZoneInfo("Asia/Tokyo")).replace(tzinfo=None)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO search_history (keyword, result_count, searched_at)
                VALUES (%s, %s, %s)
                """,
                (keyword, result_count, searched_at),
            )
        conn.commit()


def add_monitor_keyword(keyword):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO monitor_keywords (keyword) VALUES (%s)",
                (keyword,),
            )
        conn.commit()


def get_monitor_keywords():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, keyword, is_active, created_at "
                "FROM monitor_keywords ORDER BY id ASC"
            )
            keywords = cur.fetchall()
    return keywords


def get_monitor_runs(limit=20):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, started_at, keywords, total_count, new_count, "
                "price_down_count, slack_status, status, error_message, completed_at "
                "FROM monitor_runs ORDER BY id DESC LIMIT %s",
                (limit,),
            )
            monitor_runs = cur.fetchall()
    return monitor_runs


def get_active_monitor_keywords():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT keyword FROM monitor_keywords "
                "WHERE is_active = TRUE ORDER BY id ASC"
            )
            rows = cur.fetchall()
    keywords = [row[0] for row in rows]
    return keywords


def insert_monitor_run(started_at, keywords):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO monitor_runs ("
                "started_at, keywords, slack_status, status) "
                "VALUES (%s, %s, %s, %s) RETURNING id",
                (started_at, keywords, "なし", "running"),
            )
            monitor_run_id = cur.fetchone()[0]
        conn.commit()
    return monitor_run_id


def update_monitor_run(
    monitor_run_id,
    total_count,
    new_count,
    price_down_count,
    slack_status,
    status,
    error_message,
    completed_at,
):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE monitor_runs SET "
                "total_count = %s, "
                "new_count = %s, "
                "price_down_count = %s, "
                "slack_status = %s, "
                "status = %s, "
                "error_message = %s, "
                "completed_at = %s "
                "WHERE id = %s",
                (
                    total_count,
                    new_count,
                    price_down_count,
                    slack_status,
                    status,
                    error_message,
                    completed_at,
                    monitor_run_id,
                ),
            )
        conn.commit()


def run_monitored_search():
    app.logger.info("監視開始")
    started_at = datetime.now(ZoneInfo("Asia/Tokyo")).replace(tzinfo=None)
    monitor_run_id = None
    total_count = 0
    new_count = 0
    price_down_count = 0
    slack_status = "なし"
    status = "success"
    error_message = None
    monitor_result = {
        "total_count": 0,
        "new_count": 0,
        "price_down_count": 0,
        "slack_status": "なし",
    }

    try:
        keywords = get_active_monitor_keywords()
        app.logger.info(
            "キーワード: %s",
            ", ".join(keywords) if keywords else "なし",
        )

        if not keywords:
            return None

        try:
            monitor_run_id = insert_monitor_run(
                started_at,
                ", ".join(keywords),
            )
        except Exception:
            app.logger.exception("監視実行履歴の保存に失敗しました")

        notification_settings = get_notification_settings()
        result = run_search_keywords(
            keywords,
            notification_settings,
            monitor_result,
        )
        total_count = monitor_result["total_count"]
        new_count = monitor_result["new_count"]
        price_down_count = monitor_result["price_down_count"]
        slack_status = monitor_result["slack_status"]
        return result
    except Exception as exc:
        status = "failure"
        error_message = str(exc)
        app.logger.exception("監視エラー")
        raise
    finally:
        if monitor_run_id is not None:
            completed_at = datetime.now(ZoneInfo("Asia/Tokyo")).replace(
                tzinfo=None
            )
            try:
                update_monitor_run(
                    monitor_run_id,
                    total_count,
                    new_count,
                    price_down_count,
                    slack_status,
                    status,
                    error_message,
                    completed_at,
                )
            except Exception:
                app.logger.exception("監視実行履歴の更新に失敗しました")
        app.logger.info("監視完了")


def toggle_monitor_keyword(keyword_id):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE monitor_keywords SET is_active = NOT is_active WHERE id = %s",
                (keyword_id,),
            )
        conn.commit()


def delete_monitor_keyword(keyword_id):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM monitor_keywords WHERE id = %s",
                (keyword_id,),
            )
        conn.commit()


def get_search_history():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, keyword, result_count, searched_at "
                "FROM search_history ORDER BY id DESC"
            )
            history = cur.fetchall()
    return history


def get_product_history():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT product_name, keyword, price, product_url, checked_at, item_code "
                "FROM product_history ORDER BY checked_at DESC"
            )
            history = cur.fetchall()
    return history


def get_product_history_by_item_code(item_code):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT product_name, keyword, price, product_url, checked_at, item_code "
                "FROM product_history "
                "WHERE item_code = %s ORDER BY checked_at ASC",
                (item_code,),
            )
            history = cur.fetchall()
    return history


def convert_product_history_to_jst(history):
    jst = ZoneInfo("Asia/Tokyo")
    utc = ZoneInfo("UTC")
    converted_history = []

    for record in history:
        checked_at = record[4]
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=utc)
        checked_at = checked_at.astimezone(jst)
        converted_history.append(record[:4] + (checked_at,) + record[5:])

    return converted_history


def get_search_history_keyword(history_id):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT keyword FROM search_history WHERE id = %s",
                (history_id,),
            )
            record = cur.fetchone()
    keyword = record[0] if record else None
    return keyword


def delete_search_history(history_id):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM search_history WHERE id = %s",
                (history_id,),
            )
        conn.commit()


def clear_search_history():
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM search_history")
        conn.commit()


@app.route("/monitor/toggle/<int:keyword_id>", methods=["POST"])
def toggle_monitor(keyword_id):
    toggle_monitor_keyword(keyword_id)
    return redirect(url_for("monitor"))


@app.route("/monitor/delete/<int:keyword_id>", methods=["POST"])
def delete_monitor(keyword_id):
    delete_monitor_keyword(keyword_id)
    return redirect(url_for("monitor"))


@app.route("/monitor/run", methods=["POST"])
def run_monitor_now():
    run_monitored_search()
    return redirect(url_for("monitor"))


@app.route("/api/monitor/run", methods=["POST"])
@csrf.exempt
def run_monitor_api():
    if not verify_scheduler_token():
        return jsonify(status="unauthorized"), 401

    result = run_monitored_search()

    if result is None:
        return jsonify(status="no_active_keywords")

    return jsonify(status="success")


@app.route("/monitor", methods=["GET", "POST"])
def monitor():
    if request.method == "POST":
        keyword = request.form.get("keyword", "").strip()
        if keyword:
            add_monitor_keyword(keyword)
        return redirect(url_for("monitor"))

    monitor_keywords = get_monitor_keywords()
    monitor_runs = get_monitor_runs()
    notification_settings = get_notification_settings()
    return render_template(
        "monitor.html",
        monitor_keywords=monitor_keywords,
        monitor_runs=monitor_runs,
        notification_settings=notification_settings,
    )


@app.route("/monitor/settings", methods=["POST"])
def update_monitor_settings():
    notify_new_items = request.form.get("notify_new_items") == "on"
    notify_price_drops = request.form.get("notify_price_drops") == "on"
    notify_no_change = request.form.get("notify_no_change") == "on"
    try:
        min_price_drop_amount = max(
            0,
            int(request.form.get("min_price_drop_amount") or 0),
        )
    except ValueError:
        min_price_drop_amount = 0

    try:
        min_price_drop_percent = float(
            request.form.get("min_price_drop_percent") or 0
        )
        if not math.isfinite(min_price_drop_percent):
            min_price_drop_percent = 0
        min_price_drop_percent = max(0, min_price_drop_percent)
    except ValueError:
        min_price_drop_percent = 0

    update_notification_settings(
        notify_new_items,
        notify_price_drops,
        notify_no_change,
        min_price_drop_amount,
        min_price_drop_percent,
    )
    return redirect(url_for("monitor"))


@app.route("/history/clear/confirm", methods=["GET"])
def clear_history_confirm():
    return render_template("clear_history_confirm.html")


@app.route("/product-history")
def product_history():
    history = convert_product_history_to_jst(get_product_history())
    return render_template("product_history.html", history=history)


@app.route("/product-history/<item_code>")
def product_history_detail(item_code):
    history = convert_product_history_to_jst(
        get_product_history_by_item_code(item_code)
    )
    graph_labels = [
        record[4].strftime("%Y-%m-%d %H:%M")
        for record in history
    ]
    graph_prices = [record[2] for record in history]

    return render_template(
        "product_history.html",
        history=history,
        detail=True,
        graph_labels=graph_labels,
        graph_prices=graph_prices,
    )


@app.route("/history/clear", methods=["POST"])
def clear_history():
    clear_search_history()
    return redirect(url_for("index"))


@app.route("/history/delete/<int:history_id>", methods=["POST"])
def delete_history(history_id):
    delete_search_history(history_id)
    return redirect(url_for("index"))


@app.route("/history/research/<int:history_id>", methods=["POST"])
def research_history(history_id):
    global stored_results, stored_keyword, stored_searched, stored_error

    history_keyword = get_search_history_keyword(history_id)
    if history_keyword is None:
        return redirect(url_for("index"))

    stored_keyword = history_keyword
    stored_results = []
    stored_searched = True
    stored_error = None

    try:
        keywords = [
            keyword.strip()
            for keyword in history_keyword.split(", ")
            if keyword.strip()
        ]
        search_results = run_search_keywords(keywords)
        stored_results = search_results.to_dict(orient="records")
        save_search_history(", ".join(keywords), len(stored_results))
    except Exception:
        app.logger.exception("検索エラー")
        stored_error = "検索中にエラーが発生しました"

    return redirect(url_for("index"))


PAGE_SIZE = 10
stored_results = []
stored_keyword = ""
stored_searched = False
stored_error = None

@app.route("/", methods=["GET", "POST"])
def index():
    global stored_results, stored_keyword, stored_searched, stored_error

    page = request.args.get("page", 1, type=int) or 1
    sort = request.args.get("sort", "standard")
    if sort not in {"standard", "price_asc", "price_desc"}:
        sort = "standard"

    if request.method == "POST":
        page = 1
        stored_keyword = request.form.get("keyword", "")
        stored_results = []
        stored_searched = True
        stored_error = None

        try:
            keywords = [
                line.strip()
                for line in stored_keyword.splitlines()
                if line.strip()
            ]
            search_results = run_search_keywords(keywords)
            stored_results = search_results.to_dict(orient="records")
            save_search_history(", ".join(keywords), len(stored_results))
        except Exception:
            app.logger.exception("検索エラー")
            stored_error = "検索中にエラーが発生しました"

    display_results = [dict(product) for product in stored_results]
    lowest_prices = {}

    for product in display_results:
        try:
            price = float(str(product.get("価格")).replace(",", ""))
            if not math.isfinite(price):
                raise ValueError
        except (TypeError, ValueError):
            product["_sort_price"] = None
            continue

        product["_sort_price"] = price
        keyword = product.get("検索キーワード")
        if keyword not in lowest_prices or price < lowest_prices[keyword]:
            lowest_prices[keyword] = price

    for product in display_results:
        price = product.get("_sort_price")
        keyword = product.get("検索キーワード")
        lowest_price = lowest_prices.get(keyword)
        if price is None or lowest_price is None:
            product["price_comparison"] = "価格比較なし"
        elif price == lowest_price:
            product["price_comparison"] = "最安値"
        else:
            difference = price - lowest_price
            product["price_comparison"] = (
                f"最安値より +{difference:g}円"
            )

    grouped_results = {}
    for product in display_results:
        keyword = product.get("検索キーワード")
        grouped_results.setdefault(keyword, []).append(product)

    display_results = []
    for products in grouped_results.values():
        if sort in {"price_asc", "price_desc"}:
            valid_results = [
                product
                for product in products
                if product["_sort_price"] is not None
            ]
            invalid_results = [
                product
                for product in products
                if product["_sort_price"] is None
            ]
            valid_results.sort(
                key=lambda product: product["_sort_price"],
                reverse=sort == "price_desc",
            )
            products = valid_results + invalid_results
        display_results.extend(products)

    total_pages = (len(display_results) + PAGE_SIZE - 1) // PAGE_SIZE
    if total_pages:
        current_page = max(1, min(page, total_pages))
        start = (current_page - 1) * PAGE_SIZE
        results = display_results[start:start + PAGE_SIZE]
    else:
        current_page = 1
        results = []

    history = get_search_history()
    monitor_keywords = get_monitor_keywords()
    monitor_runs = get_monitor_runs(limit=1)
    active_keyword_count = sum(
        1 for record in monitor_keywords if record[2]
    )
    latest_monitor_run = monitor_runs[0] if monitor_runs else None

    return render_template(
        "index.html",
        keyword=stored_keyword,
        results=results,
        searched=stored_searched,
        error=stored_error,
        current_page=current_page,
        total_pages=total_pages,
        sort=sort,
        history=history,
        active_keyword_count=active_keyword_count,
        latest_monitor_run=latest_monitor_run,
    )


if __name__ == "__main__":
    app.run(debug=True)