# 商品検索・価格監視ツール

![CI](https://github.com/masae105/product-price-monitor/actions/workflows/ci.yml/badge.svg)

## 概要

FlaskとPostgreSQLを使用した商品検索・価格監視Webアプリです。
楽天市場APIで商品を検索し、検索履歴と商品価格履歴を保存します。
監視キーワードを登録し、新商品や値下げ商品を通知条件に応じてSlackへ通知します。
商品ごとの価格推移をグラフで確認でき、Cloud Run、Cloud SQL、Cloud Schedulerを利用した定期監視にも対応しています。

検索画面、監視画面、価格履歴画面を一つのWebアプリにまとめた、商品検索と価格監視のポートフォリオです。

## 主な機能

- 商品キーワード検索・複数キーワード検索
- 複数キーワード検索時の重複商品コードの自動除去
- 検索履歴の保存・表示・再検索・削除
- 監視キーワードの登録・有効/無効切替・手動実行
- 新商品・値下げ商品の検出
- ゼロ除算ガード、一時的なAPIエラー時の指数バックオフ再試行
- 最低値下げ額・最低値下げ率・変化なし通知の設定
- Slack通知（Block Kit対応。フォールバック用テキストも保持し、新商品・値下げ商品を各最大10件までに制限して通知）
- 商品価格履歴の保存・商品別価格推移グラフ（Chart.js）
- ログイン認証（Werkzeugパスワードハッシュ + Flaskセッション）
- Flask-WTFによるCSRF保護（OIDC認証済み監視APIを除く）
- トップページの監視ダッシュボード・監視実行履歴の表示
- Cloud Run、Cloud SQL（PostgreSQL）、Cloud Schedulerによる定期監視
- OIDC認証による監視APIの保護
- Cloud Loggingによる監視ログ・エラーログ確認
- GitHub Actions + RuffによるCI（静的解析・PostgreSQLコンテナ上の自動テスト）

## ログイン

登録済みユーザーはユーザー名とパスワードでログインします。パスワードはWerkzeugでハッシュ化して保存し、ログイン後はFlaskセッションを使用します。ユーザー登録機能はありません。

公開URLの通常画面とWeb APIはログインが必要です。`/api/monitor/run` はセッション認証の対象外ですが、Cloud Scheduler用のOIDC認証で保護されています。

## 画面と価格推移

### 商品検索

検索キーワードを1つ、または複数行で入力して楽天市場の商品を検索できます。
検索結果では価格順の並び替え、商品ページへのリンク、商品ごとの「価格推移を見る」リンクを利用できます。

### 商品別価格推移

商品識別子ごとに保存した `product_history` の価格と確認日時を使い、既存の価格履歴画面で折れ線グラフを表示します。
グラフはChart.jsをCDNから読み込んで描画しています。新しいPythonライブラリは使用していません。

### 監視ダッシュボード

トップページには、次の監視状況を表示します。

- 監視中キーワード数
- 最終監視実行日時
- 最終監視の取得件数
- 新商品件数
- 値下げ件数
- 最終監視の結果（成功、失敗、実行中）

監視実行がまだない場合も、件数や結果は `-` と表示されます。

### 監視実行履歴

監視画面では、実行日時、キーワード、取得件数、新商品件数、値下げ件数、Slackの状態、実行結果、完了日時を確認できます。
失敗時はエラー内容も確認できます。

## 通知設定

監視画面では以下の設定を変更できます。

- `notify_new_items`: 新商品をSlack通知するかどうか
- `notify_price_drops`: 値下げ商品をSlack通知するかどうか
- `notify_no_change`: 新商品・値下げ商品の通知対象がなくてもSlack通知するかどうか
- `min_price_drop_amount`: 通知対象とする最低値下げ額
- `min_price_drop_percent`: 通知対象とする最低値下げ率

`notify_new_items` が `false` の場合、新商品はSlack通知の対象から除外されます。
`notify_price_drops` が `false` の場合、値下げ商品はSlack通知の対象から除外されます。

最低値下げ額と最低値下げ率がどちらも0より大きい場合は、値下げ額と値下げ率の両方の条件を満たした商品だけが通知対象になります。どちらか一方の閾値が0以下の場合、その閾値の条件は無効です。

不正な文字列や負の値が送信された場合でも、アプリ側でバリデーションを行い `0` に丸めることでエラー（500）を防止しています。

値下げ率は次の式で計算します。

```text
(前回価格 - 現在価格) / 前回価格 * 100
```

`notify_no_change` が `true` の場合、新商品・値下げ商品の通知対象がなくてもSlack通知を送信します。

通常検索と検索履歴からの再検索では、`notification_settings` を指定せず、従来の通知動作を使用します。

## 技術構成

- Python 3.13
- Flask / Flask-WTF / Gunicorn
- PostgreSQL / psycopg (`psycopg[binary]`)
- pandas / openpyxl / requests / python-dotenv / google-auth
- Slack Webhook / 楽天市場API
- Google Cloud Run / Cloud SQL for PostgreSQL / Cloud Scheduler / Cloud Logging / Secret Manager
- GitHub Actions / Ruff / unittest

依存パッケージは [requirements.txt](requirements.txt)、Ruffの設定は [pyproject.toml](pyproject.toml)、CIワークフローは [.github/workflows/ci.yml](.github/workflows/ci.yml) で管理しています。

## 品質管理・CI

- GitHub Actions + RuffによるCIを導入し、`main` ブランチへのpush / Pull Requestごとに静的解析（`ruff check .`）と単体テスト（全27件）を自動実行します。
- GitHub Actions上に使い捨てのPostgreSQL 16サービスコンテナを起動します。スキーマとマイグレーションを適用してから単体テストを実行するため、ローカル環境に依存せずDB連携テストまで検証できます。
- 楽天市場APIは429 / 5xx・通信エラー時に指数バックオフで再試行し、JSONレスポンスと各商品項目の型を検証します。
- DB接続は `with` 文に統一し、例外時の接続リークを防ぎ、トランザクションのロールバックを安全に行います。

## データベース

基本の5テーブルは [schema.sql](schema.sql)、ログイン認証用の `users` テーブルは [migrations/001_create_users.sql](migrations/001_create_users.sql) で作成します。

### search_history

検索履歴を保存するテーブルです。

- `id`: 自動採番される検索履歴ID
- `keyword`: 検索キーワード
- `result_count`: 検索結果件数
- `searched_at`: 検索日時

### monitor_keywords

監視対象のキーワードを保存するテーブルです。

- `id`: 自動採番される監視キーワードID
- `keyword`: 監視キーワード
- `is_active`: 監視対象として有効かどうか
- `created_at`: 登録日時

### notification_settings

監視通知設定を保存するテーブルです。`id = 1` の行を使用します。

- `id`: 設定ID
- `notify_new_items`: 新商品通知の有効・無効
- `notify_price_drops`: 値下げ通知の有効・無効
- `notify_no_change`: 変化なし通知の有効・無効
- `min_price_drop_amount`: 最低値下げ額
- `min_price_drop_percent`: 最低値下げ率

### product_history

商品の価格履歴を保存するテーブルです。

- `id`: 自動採番される履歴ID
- `keyword`: 検索キーワード
- `item_code`: 楽天APIの商品コード。検索データでは `ASIN` 列名に格納
- `product_name`: 商品名
- `price`: 価格
- `product_url`: 商品URL
- `checked_at`: 確認日時

### monitor_runs

監視処理の実行履歴を保存するテーブルです。

- `id`: 自動採番される実行履歴ID
- `started_at`: 実行開始日時
- `keywords`: 実行対象のキーワード
- `total_count`: 取得件数
- `new_count`: 新商品件数
- `price_down_count`: 値下げ件数
- `slack_status`: Slack通知の状態
- `status`: `running`、`success`、`failure` などの実行結果
- `error_message`: 失敗時のエラー内容
- `completed_at`: 実行完了日時

### users

ログイン認証用のユーザー情報を保存します。`password_hash` にパスワードのハッシュを保存します。業務データのテーブルとはユーザーIDで紐付けていません。

- `id`: 自動採番されるユーザーID
- `username`: 一意なユーザー名
- `password_hash`: パスワードハッシュ
- `created_at`: 作成日時

## 自動監視の流れ

Cloud SchedulerからCloud Runの `/api/monitor/run` へOIDCトークン付きのPOSTリクエストを送ると、次の処理が実行されます。

```mermaid
flowchart TD
    scheduler["Cloud Scheduler<br/>OIDCトークン付き POST /api/monitor/run"]
    app["Flask / Cloud Run<br/>OIDCトークン検証"]
    auth{"OIDC認証成功?"}
    unauthorized["HTTP 401"]
    keywords[("Cloud SQL for PostgreSQL<br/>有効な監視キーワード取得")]
    rakuten["楽天市場API<br/>商品検索・リトライ・重複除去"]
    history[("Cloud SQL for PostgreSQL<br/>価格履歴を取得・比較")]
    slack["Slack Webhook<br/>新商品・値下げ商品を各最大10件まで通知"]
    runs[("Cloud SQL for PostgreSQL<br/>monitor_runsへ実行結果を保存")]

    scheduler --> app
    app --> auth
    auth -->|失敗| unauthorized
    auth -->|成功| keywords
    keywords --> rakuten
    rakuten --> history
    history --> slack
    slack --> runs
```

`/api/monitor/run` はWebセッション認証を適用せず、OIDCトークンを検証します。`SCHEDULER_SERVICE_ACCOUNT` が未設定の場合やトークン検証に失敗した場合は監視処理を実行せずHTTP 401を返します。

監視画面からの手動実行は、Web画面側の処理から同じ監視ロジックを利用します。

## プロジェクト構成

```text
.github/
  workflows/
    ci.yml
pyproject.toml
app.py
bot.py
rakuten.py
product_history.py
slack.py
config.py
filter.py
excel.py
schema.sql
migrations/
  001_create_users.sql
Dockerfile
requirements.txt
rakuten_test.py
test_app.py
test_rakuten_bot.py
test_slack.py
test_price_down.py
test_notification_settings.py
templates/
  login.html
  index.html
  monitor.html
  product_history.html
  clear_history_confirm.html
```

主要ファイル:

- `app.py`: Flaskアプリ、Web画面、検索履歴、監視キーワード、通知設定のバリデーション、監視実行履歴、監視API、OIDCトークン検証
- `bot.py`: 楽天検索結果の整形、ASIN重複除去、価格履歴との比較、新商品・値下げ判定、通知処理、処理時間ログ
- `rakuten.py`: 楽天市場APIの呼び出し（429 / 5xx / 通信エラーの指数バックオフ再試行・JSON型検証）とDataFrame化
- `product_history.py`: PostgreSQL接続、最新価格取得、価格履歴保存
- `filter.py`: 検索結果のフィルタリング
- `excel.py`: 検索結果のExcel保存
- `slack.py`: Slack WebhookへのBlock Kit通知（プレーンテキストのフォールバック付き）と通知メッセージ作成
- `config.py`: 除外ワード、出力ファイル名、Slack Webhook URLの読み込み
- `rakuten_test.py`: 楽天APIの接続確認用スクリプト
- `pyproject.toml`: Ruffの設定
- `.github/workflows/ci.yml`: GitHub ActionsのCIワークフロー
- `schema.sql`: 基本の5テーブルと通知設定初期データの作成
- `migrations/001_create_users.sql`: ログイン認証用 `users` テーブルの作成
- `Dockerfile`: Cloud Run向けコンテナイメージの定義。Gunicornで `app:app` を起動
- `templates/`: ログイン、検索、監視、価格履歴などのHTMLテンプレート

## テスト・Lint

標準ライブラリの `unittest` とRuffを使用します。

```bash
ruff check .
python -m unittest discover -v
```

`python -m unittest discover -v` では全27件のテストを実行します。

- `test_app.py`: Scheduler OIDCトークン検証（401 / 200）、通知設定の入力バリデーション、Cloud SQL接続設定、確認用ルートの削除
- `test_rakuten_bot.py`: API一時エラー時の再試行・JSON検証、ASIN重複除去、ゼロ除算ガード、空データ処理、Excel出力の切替
- `test_slack.py`: Slack通知ペイロード、Block Kit整形（特殊文字・価格差・セクション別件数上限）と送信処理の検証
- `test_price_down.py`: 前回価格より現在価格が安い商品の検出、価格履歴がない新商品の検出、履歴関数の呼び出し内容
- `test_notification_settings.py`: 最低値下げ額300円・最低値下げ率5%で通知対象になるケース、各閾値を上げたときに通知対象外になるケース、両閾値0で通知対象になるケース

## ローカル起動

### 依存パッケージのインストール

```bash
python -m pip install -r requirements.txt
```

### Flaskの開発サーバーで起動

```bash
python -m flask --app app run
```

### Gunicornで起動

```bash
gunicorn --bind :8080 --workers 1 --threads 8 --timeout 0 app:app
```

ローカル環境では、アプリが使用する以下の環境変数を設定してください。

- `DB_HOST`
- `DB_NAME`
- `DB_USER`
- `DB_PASSWORD`
- `DB_PORT`
- `SECRET_KEY`
- `RAKUTEN_APPLICATION_ID`
- `RAKUTEN_ACCESS_KEY`
- `SLACK_WEBHOOK_URL`
- `SCHEDULER_SERVICE_ACCOUNT`: 監視APIのOIDCトークン検証に使用するサービスアカウントのメールアドレス
- `CLOUD_SQL_CONNECTION_NAME`: Cloud RunでCloud SQL Unixソケット接続を使う場合のみ設定

データベースを新規作成する場合は、対象のPostgreSQLデータベースに接続してから次のSQLを実行します。

```bash
psql -f schema.sql
psql -f migrations/001_create_users.sql
```

既存のデータベースでは `schema.sql` を再実行せず、usersテーブルのmigrationのみ適用してください。

`SECRET_KEY` は必須です。未設定の場合、アプリは起動しません。秘密値はREADMEやソースに記載せず、ローカルでは `.env`、Cloud RunではSecret Managerから設定してください。

## Cloud Run

クラウド環境では、次の構成で検索と監視を実行します。

```text
楽天市場API
  ↓
Flaskアプリ / Cloud Run
  ↓
Cloud SQL（PostgreSQL）
```

定期監視ではCloud SchedulerがCloud Runの監視APIを呼び出します。
楽天APIの認証情報、DB接続情報、Slack Webhook URLなどの機密情報はSecret Managerで管理し、Cloud Runの環境変数として渡します。

`K_SERVICE` と `CLOUD_SQL_CONNECTION_NAME` の両方が設定されている場合は、`/cloudsql/<CLOUD_SQL_CONNECTION_NAME>` のUnixソケット経由でCloud SQLへ接続します。どちらかが設定されていない場合は `DB_HOST` を使用します。

デプロイには [Dockerfile](Dockerfile) を使用します。現在確認されているデプロイコマンドは次のとおりです。

```bash
gcloud run deploy rakuten-search-tool --source . --region asia-northeast1
```

コンテナは `PORT` 環境変数を使用し、指定がない場合は8080番ポートでGunicornを起動します。

Cloud Runで使用するDB接続情報、楽天API認証情報、Slack Webhook URLなどの秘密情報は、ソースコードやREADMEに直接記載しません。ローカルでは `.env` を利用できますが、秘密情報をGitHubへコミットしないでください。

通常のWeb画面はログイン必須です。定期監視用の `/api/monitor/run` はFlaskセッション認証の対象外とし、OIDCトークンを検証してCloud Schedulerからの認証済みリクエストのみ監視処理を実行します。トークンのメールアドレスは `SCHEDULER_SERVICE_ACCOUNT` と照合されます。

監視開始・完了や検索エラーなどのアプリログは `logging` / `app.logger` で出力し、Cloud Loggingで監視状況や例外のスタックトレースを確認できます。

## Cloud Scheduler

現在確認されている定期監視の設定は次のとおりです。

- ジョブ名: `rakuten-search-daily`
- リージョン: `asia-northeast1`
- スケジュール: `0 6 * * *`
- タイムゾーン: `Asia/Tokyo`
- HTTPメソッド: `POST`
- パス: `/api/monitor/run`
- 認証: OIDC
- 実行用サービスアカウント: Cloud Scheduler専用サービスアカウント

Cloud SchedulerからのリクエストにはOIDCトークンを付与します。
Flask側ではトークンを検証し、`SCHEDULER_SERVICE_ACCOUNT` に設定されたCloud Scheduler専用サービスアカウントからのリクエストであることを確認します。

認証に失敗した場合はHTTP 401を返し、監視処理は実行しません。

`/api/monitor/run` は認証成功後、有効な監視キーワードを取得し、通知設定を適用した監視検索を実行します。
Cloud Schedulerからの正常な実行ではHTTP 200、OIDCトークンなしの直接リクエストではHTTP 401を返します。

## ログ

監視検索の実行時はCloud Loggingで次のログを確認できます。

```text
監視開始
キーワード: USBハブ, HDMIケーブル
取得件数: 30
新商品: 0
値下げ: 0
Slack通知: 送信
監視完了
```

アプリの監視ログ・検索エラーは `logging` / `app.logger` で出力されます。例外時はスタックトレースも記録されます。

`新商品` と `値下げ` は、通知設定と最低値下げ額・最低値下げ率を適用した後の実際の通知対象件数です。

Slack通知の状態は次の3種類です。

- `Slack通知: なし`: 通知条件に該当せず、Slack送信を呼び出していない
- `Slack通知: 送信`: Slack送信に成功した
- `Slack通知: 失敗`: Slack送信を呼び出したが、成功しなかった

エラー時は、例えば `監視エラー: 403 Client Error: CLIENT_IP_NOT_ALLOWED` のような概要が記録されます。監視入口では `app.logger.exception()` によるスタックトレースも出力します。SlackのHTTPエラーではレスポンス本文ではなくHTTPステータスを記録します。

## 注意事項

- APIキー、楽天Access Key、DBパスワード、Slack Webhook URLなどの秘密情報をREADMEやソースコードへ記載しないでください。
- ローカルの秘密情報には `.env` を使用し、GitHubへコミットしないでください。
- Cloud RunではSecret Managerを利用して秘密情報を環境変数へ渡してください。
- Cloud Run本番環境では `SCHEDULER_SERVICE_ACCOUNT` と `CLOUD_SQL_CONNECTION_NAME` を適切に設定してください。
- Cloud Schedulerから監視APIを実行する場合は、OIDC認証と専用サービスアカウントを設定してください。
- `/api/monitor/run` はOIDCトークンを検証し、未認証のリクエストでは監視処理を実行しません。
- `schema.sql` 実行時には、接続先データベースと実行権限を確認してください。
