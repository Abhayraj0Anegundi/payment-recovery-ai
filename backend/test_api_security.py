import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from api import app, _client_ip, _load_transaction_detail


class TestApiSecurity(unittest.TestCase):
    def test_rate_limit_uses_proxy_appended_address_not_caller_supplied_prefix(self):
        with app.test_request_context(
            "/",
            headers={"X-Forwarded-For": "198.51.100.77, 203.0.113.24"},
        ):
            self.assertEqual(_client_ip(), "203.0.113.24")

    def test_rate_limit_falls_back_to_remote_address_without_forwarded_header(self):
        with app.test_request_context("/", environ_base={"REMOTE_ADDR": "192.0.2.10"}):
            self.assertEqual(_client_ip(), "192.0.2.10")

    def test_api_rejects_oversized_request_bodies_before_route_processing(self):
        response = app.test_client().post(
            "/api/webhook/payment-failed",
            data=b"x" * (64 * 1024 + 1),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 413)

    def test_health_endpoint_initializes_a_synthetic_database_once(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "demo.db"
            with patch.dict(app.config, {"DB_PATH": str(database_path)}):
                client = app.test_client()
                first = client.get("/health")
                second = client.get("/health")

                self.assertEqual(first.status_code, 200)
                self.assertEqual(first.json, {"status": "ok", "database": "ok"})
                self.assertEqual(second.status_code, 200)
                self.assertTrue(database_path.exists())

                connection = sqlite3.connect(database_path)
                try:
                    rows = connection.execute(
                        "SELECT customer_name, customer_phone FROM transactions"
                    ).fetchall()
                finally:
                    connection.close()

                self.assertEqual(len(rows), 8)
                self.assertTrue(all(name.startswith("Demo customer ") for name, _ in rows))
                self.assertTrue(all(phone == "0000000000" for _, phone in rows))

    def test_health_endpoint_reports_corrupt_database_as_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "corrupt.db"
            database_path.write_text("not a sqlite database", encoding="utf-8")
            with patch.dict(app.config, {"DB_PATH": str(database_path)}):
                response = app.test_client().get("/health")
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json["database"], "unavailable")

    def test_security_headers_are_present_on_health_response(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(app.config, {"DB_PATH": str(Path(directory) / "demo.db")}):
                response = app.test_client().get("/health")
                self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(response.headers["X-Frame-Options"], "DENY")
                self.assertEqual(
                    response.headers["Referrer-Policy"],
                    "strict-origin-when-cross-origin",
                )
                self.assertIn("camera=()", response.headers["Permissions-Policy"])

    def test_api_does_not_enable_wildcard_cross_origin_access(self):
        response = app.test_client().options(
            "/api/metrics/summary",
            headers={
                "Origin": "https://untrusted.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)

    def test_public_transaction_detail_redacts_customer_identifiers_and_free_text(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript(
            Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        )
        with connection:
            cursor = connection.execute(
                """INSERT INTO transactions
                   (customer_name, customer_phone, amount, currency,
                    razorpay_failure_code, failure_note, original_payment_method)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    "Riya Private",
                    "9876543210",
                    149900,
                    "INR",
                    "other",
                    "Contact Riya Private at riya@example.test",
                    "card",
                ),
            )
            transaction_id = cursor.lastrowid
            decision = connection.execute(
                """INSERT INTO decisions
                   (transaction_id, attempt_number, root_cause, classification_method,
                    strategy_chosen, reasoning_string)
                   VALUES (?, 1, 'bank_timeout', 'rule', 'retry_same_method', ?)""",
                (transaction_id, "Failure note: Contact Riya Private at riya@example.test"),
            )
            connection.execute(
                """INSERT INTO messages (transaction_id, decision_id, message_text, payment_link)
                   VALUES (?, ?, ?, ?)""",
                (
                    transaction_id,
                    decision.lastrowid,
                    "Hello Riya Private, please retry.",
                    "https://example.test/pay",
                ),
            )
            connection.execute(
                """INSERT INTO audit_log (transaction_id, actor, action, reasoning_string)
                   VALUES (?, 'system', 'webhook_received', ?)""",
                (transaction_id, "Received for Riya Private: 9876543210"),
            )

        try:
            detail = _load_transaction_detail(connection, transaction_id)
            serialized = json.dumps(detail)
            self.assertEqual(
                detail["transaction"]["customer_name"],
                f"Demo customer #{transaction_id}",
            )
            self.assertNotIn("customer_phone", detail["transaction"])
            self.assertNotIn("failure_note", detail["transaction"])
            self.assertNotIn("Riya Private", serialized)
            self.assertNotIn("9876543210", serialized)
            self.assertNotIn("riya@example.test", serialized)
            self.assertIn("[redacted]", serialized)
        finally:
            connection.close()

    def test_razorpay_shaped_payment_failed_event_requires_valid_signature(self):
        provider_payloads = [
            {
                "event": "payment.failed",
                "payload": {"payment": {"entity": {"amount": 149900, "currency": "INR"}}},
            },
            {
                "event": "payment.failed",
                "amount": 149900,
                "payload": {"payment": {"entity": {}}},
            },
        ]
        with patch("api.verify_signature", return_value=False):
            client = app.test_client()
            for payload in provider_payloads:
                response = client.post("/api/webhook/payment-failed", json=payload)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(
                    response.json["error"],
                    "invalid Razorpay webhook signature",
                )

    def test_invalid_razorpay_signature_is_rejected_without_database_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "demo.db"
            with patch.dict(app.config, {"DB_PATH": str(database_path)}):
                with patch("api.verify_signature", return_value=False):
                    response = app.test_client().post(
                        "/api/webhook/razorpay",
                        data='{"event":"payment_link.paid"}',
                        content_type="application/json",
                        headers={"X-Razorpay-Signature": "invalid", "x-razorpay-event-id": "evt-invalid"},
                    )
                self.assertEqual(response.status_code, 401)
                self.assertFalse(database_path.exists())

    def test_razorpay_webhook_requires_event_id_and_json_object(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "demo.db"
            with patch.dict(app.config, {"DB_PATH": str(database_path)}):
                with patch("api.verify_signature", return_value=True):
                    missing_id = app.test_client().post(
                        "/api/webhook/razorpay",
                        data='{"event":"payment_link.paid"}',
                        content_type="application/json",
                        headers={"X-Razorpay-Signature": "valid"},
                    )
                    non_object = app.test_client().post(
                        "/api/webhook/razorpay",
                        data='["not", "an", "object"]',
                        content_type="application/json",
                        headers={
                            "X-Razorpay-Signature": "valid",
                            "x-razorpay-event-id": "evt-array",
                        },
                    )
                self.assertEqual(missing_id.status_code, 400)
                self.assertEqual(non_object.status_code, 400)
                self.assertFalse(database_path.exists())

    def test_signed_webhook_event_id_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "demo.db"
            with patch.dict(app.config, {"DB_PATH": str(database_path)}):
                with patch("api.verify_signature", return_value=True):
                    client = app.test_client()
                    headers = {
                        "X-Razorpay-Signature": "valid",
                        "x-razorpay-event-id": "evt-duplicate-test",
                    }
                    payload = {"event": "payment.authorized", "payload": {}}
                    first = client.post("/api/webhook/razorpay", json=payload, headers=headers)
                    second = client.post("/api/webhook/razorpay", json=payload, headers=headers)

                self.assertEqual(first.status_code, 200)
                self.assertEqual(first.json["status"], "ignored")
                self.assertEqual(second.status_code, 200)
                self.assertEqual(second.json["status"], "already_processed")

    def test_payment_failed_endpoint_rejects_non_object_json(self):
        response = app.test_client().post(
            "/api/webhook/payment-failed",
            data='["not", "an", "object"]',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
