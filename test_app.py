import os
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("SECRET_KEY", "test-secret-key")

import app as app_module


class HealthCheckTest(unittest.TestCase):
    def setUp(self):
        app_module.app.config["TESTING"] = True
        app_module.app.config["WTF_CSRF_ENABLED"] = False
        self.client = app_module.app.test_client()

    def test_returns_ok_when_database_connection_succeeds(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor

        with patch.object(
            app_module,
            "get_db_connection",
            return_value=connection,
        ):
            response = self.client.get("/healthz")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})
        cursor.execute.assert_called_once_with("SELECT 1")

    def test_returns_error_without_details_when_database_connection_fails(self):
        with patch.object(
            app_module,
            "get_db_connection",
            side_effect=RuntimeError("private database detail"),
        ), patch.object(app_module.app.logger, "exception") as mock_log:
            response = self.client.get("/healthz")

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.get_json(), {"status": "error"})
        self.assertNotIn("private database detail", response.get_data(as_text=True))
        mock_log.assert_called_once()


class SchedulerRunApiTest(unittest.TestCase):
    def setUp(self):
        app_module.app.config["TESTING"] = True
        app_module.app.config["WTF_CSRF_ENABLED"] = False
        self.client = app_module.app.test_client()

    def test_missing_token_returns_401(self):
        with patch.object(app_module, "SCHEDULER_SERVICE_ACCOUNT", "scheduler@example.com"):
            response = self.client.post("/api/monitor/run")

        self.assertEqual(response.status_code, 401)

    def test_malformed_bearer_header_returns_401(self):
        with patch.object(app_module, "SCHEDULER_SERVICE_ACCOUNT", "scheduler@example.com"):
            response = self.client.post(
                "/api/monitor/run",
                headers={"Authorization": "Basic not-a-bearer-token"},
            )

        self.assertEqual(response.status_code, 401)

    def test_token_verification_error_returns_401(self):
        with patch.object(app_module, "SCHEDULER_SERVICE_ACCOUNT", "scheduler@example.com"), \
                patch.object(
                    app_module.id_token,
                    "verify_oauth2_token",
                    side_effect=ValueError("invalid token"),
                ):
            response = self.client.post(
                "/api/monitor/run",
                headers={"Authorization": "Bearer invalid-token"},
            )

        self.assertEqual(response.status_code, 401)

    def test_unexpected_service_account_returns_401(self):
        with patch.object(app_module, "SCHEDULER_SERVICE_ACCOUNT", "scheduler@example.com"), \
                patch.object(
                    app_module.id_token,
                    "verify_oauth2_token",
                    return_value={"email": "unexpected@example.com"},
                ):
            response = self.client.post(
                "/api/monitor/run",
                headers={"Authorization": "Bearer valid-token"},
            )

        self.assertEqual(response.status_code, 401)

    def test_unconfigured_service_account_returns_401_without_verification(self):
        with patch.object(app_module, "SCHEDULER_SERVICE_ACCOUNT", ""), \
                patch.object(app_module.id_token, "verify_oauth2_token") as mock_verify:
            response = self.client.post(
                "/api/monitor/run",
                headers={"Authorization": "Bearer valid-token"},
            )

        self.assertEqual(response.status_code, 401)
        mock_verify.assert_not_called()

    def test_valid_service_account_runs_monitor_and_returns_200(self):
        with patch.object(
            app_module,
            "SCHEDULER_SERVICE_ACCOUNT",
            "scheduler@example.com",
        ), patch.object(
            app_module.id_token,
            "verify_oauth2_token",
            return_value={"email": "scheduler@example.com"},
        ), patch.object(app_module, "run_monitored_search", return_value=True) as mock_run:
            response = self.client.post(
                "/api/monitor/run",
                headers={"Authorization": "Bearer valid-token"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "success"})
        mock_run.assert_called_once_with()

    def test_debug_routes_are_not_registered(self):
        routes = {rule.rule for rule in app_module.app.url_map.iter_rules()}

        self.assertNotIn("/api/check-ip", routes)
        self.assertNotIn("/api/rakuten-test", routes)


class MonitorSettingsValidationTest(unittest.TestCase):
    def setUp(self):
        app_module.app.config["TESTING"] = True
        app_module.app.config["WTF_CSRF_ENABLED"] = False
        self.client = app_module.app.test_client()
        with self.client.session_transaction() as session:
            session["user_id"] = 1

    def test_invalid_and_negative_thresholds_are_saved_as_zero(self):
        cases = [
            ("not-an-integer", "not-a-float"),
            ("-25", "-3.5"),
        ]

        with patch.object(app_module, "update_notification_settings") as mock_update:
            for amount, percent in cases:
                with self.subTest(amount=amount, percent=percent):
                    response = self.client.post(
                        "/monitor/settings",
                        data={
                            "min_price_drop_amount": amount,
                            "min_price_drop_percent": percent,
                        },
                    )

                    self.assertEqual(response.status_code, 302)

        self.assertEqual(mock_update.call_count, len(cases))
        for update_call in mock_update.call_args_list:
            self.assertEqual(update_call.args[3:], (0, 0))


class DatabaseConnectionConfigurationTest(unittest.TestCase):
    def test_cloud_sql_socket_requires_service_and_connection_name(self):
        with patch.dict(
            os.environ,
            {"K_SERVICE": "service", "DB_HOST": "db-host"},
        ), patch.object(
            app_module,
            "CLOUD_SQL_CONNECTION_NAME",
            "project:region:instance",
        ), patch.object(app_module.psycopg, "connect") as mock_connect:
            app_module.get_db_connection()

        self.assertEqual(
            mock_connect.call_args.kwargs["host"],
            "/cloudsql/project:region:instance",
        )

        with patch.dict(
            os.environ,
            {"K_SERVICE": "service", "DB_HOST": "db-host"},
        ), patch.object(
            app_module,
            "CLOUD_SQL_CONNECTION_NAME",
            "",
        ), patch.object(app_module.psycopg, "connect") as mock_connect:
            app_module.get_db_connection()

        self.assertEqual(mock_connect.call_args.kwargs["host"], "db-host")


class CsrfProtectionTest(unittest.TestCase):
    def setUp(self):
        app_module.app.config["TESTING"] = True
        app_module.app.config["WTF_CSRF_ENABLED"] = True
        self.client = app_module.app.test_client()

    def test_normal_post_without_csrf_token_returns_400(self):
        response = self.client.post("/login", data={
            "username": "user",
            "password": "password",
        })

        self.assertEqual(response.status_code, 400)

    def test_scheduler_api_is_exempt_from_csrf_protection(self):
        with patch.object(
            app_module,
            "verify_scheduler_token",
            return_value=True,
        ), patch.object(
            app_module,
            "run_monitored_search",
            return_value=True,
        ):
            response = self.client.post("/api/monitor/run")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "success"})


if __name__ == "__main__":
    unittest.main()
