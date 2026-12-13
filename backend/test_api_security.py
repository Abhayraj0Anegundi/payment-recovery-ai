from api import app, _client_ip


def test_rate_limit_uses_proxy_appended_address_not_caller_supplied_prefix():
    with app.test_request_context(
        "/",
        headers={"X-Forwarded-For": "198.51.100.77, 203.0.113.24"},
    ):
        assert _client_ip() == "203.0.113.24"


def test_rate_limit_falls_back_to_remote_address_without_forwarded_header():
    with app.test_request_context("/", environ_base={"REMOTE_ADDR": "192.0.2.10"}):
        assert _client_ip() == "192.0.2.10"


def test_api_rejects_oversized_request_bodies_before_route_processing():
    client = app.test_client()
    response = client.post(
        "/api/webhook/payment-failed",
        data=b"x" * (64 * 1024 + 1),
        content_type="application/json",
    )
    assert response.status_code == 413


def test_api_does_not_enable_wildcard_cross_origin_access():
    client = app.test_client()
    response = client.options(
        "/api/metrics/summary",
        headers={
            "Origin": "https://untrusted.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "Access-Control-Allow-Origin" not in response.headers



def test_public_transaction_detail_redacts_customer_identifiers_and_free_text():
    import json
    import sqlite3
    from pathlib import Path

    from api import _load_transaction_detail

    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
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
            (transaction_id, decision.lastrowid, "Hello Riya Private, please retry.", "https://example.test/pay"),
        )
        connection.execute(
            """INSERT INTO audit_log (transaction_id, actor, action, reasoning_string)
               VALUES (?, 'system', 'webhook_received', ?)""",
            (transaction_id, "Received for Riya Private: 9876543210"),
        )

    detail = _load_transaction_detail(connection, transaction_id)
    serialized = json.dumps(detail)

    assert detail["transaction"]["customer_name"] == f"Demo customer #{transaction_id}"
    assert "customer_phone" not in detail["transaction"]
    assert "failure_note" not in detail["transaction"]
    assert "Riya Private" not in serialized
    assert "9876543210" not in serialized
    assert "riya@example.test" not in serialized
    assert "[redacted]" in serialized

    connection.close()



def test_razorpay_shaped_payment_failed_event_requires_valid_signature(monkeypatch):
    import api as api_module

    monkeypatch.setattr(api_module, "verify_signature", lambda _body, _signature: False)
    client = app.test_client()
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
    for payload in provider_payloads:
        response = client.post("/api/webhook/payment-failed", json=payload)
        assert response.status_code == 401
        assert response.json["error"] == "invalid Razorpay webhook signature"


def test_payment_failed_endpoint_rejects_non_object_json():
    response = app.test_client().post(
        "/api/webhook/payment-failed",
        data='["not", "an", "object"]',
        content_type="application/json",
    )
    assert response.status_code == 400
