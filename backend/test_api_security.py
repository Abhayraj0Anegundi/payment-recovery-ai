import pytest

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
