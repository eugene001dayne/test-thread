import httpx
import pytest
from fastapi.testclient import TestClient

from testthread import server as main

client = TestClient(main.app)

PUBLIC_AGENT = "http://8.8.8.8/chat"
PRIVATE_AGENT = "http://10.0.0.5/chat"
LOCAL_AGENT = "http://127.0.0.1:8000/chat"
SUITE_BODY = {"name": "demo", "agent_endpoint": PUBLIC_AGENT}


def test_saving_a_suite_with_a_public_endpoint_works():
    response = client.post("/suites", json=SUITE_BODY)
    assert response.status_code == 200
    assert [s["agent_endpoint"] for s in main.get_store().list_suites()] == [PUBLIC_AGENT]


@pytest.mark.parametrize(
    "field, value",
    [
        ("agent_endpoint", PRIVATE_AGENT),
        ("agent_endpoint", "ftp://8.8.8.8/x"),
        ("agent_endpoint", "https://user:s3cret@8.8.8.8/x"),
        ("webhook_url", PRIVATE_AGENT),
        ("webhook_url", "file:///etc/passwd"),
    ],
)
def test_unsafe_urls_are_rejected_before_anything_is_saved(field, value):
    response = client.post("/suites", json={**SUITE_BODY, field: value})
    assert response.status_code == 400
    assert field in response.json()["detail"]
    assert "s3cret" not in response.text
    assert main.get_store().list_suites() == []


def test_local_endpoints_are_accepted_when_private_targets_are_allowed(monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_TARGETS", "true")
    response = client.post("/suites", json={**SUITE_BODY, "agent_endpoint": LOCAL_AGENT})
    assert response.status_code == 200


def record_requests(monkeypatch):
    sent = []
    monkeypatch.setattr(
        httpx.Client,
        "request",
        lambda self, method, url, **kw: sent.append(url) or httpx.Response(200),
    )
    return sent


def test_webhooks_to_unsafe_addresses_are_never_sent(monkeypatch):
    sent = record_requests(monkeypatch)
    main.fire_webhook(PRIVATE_AGENT, {"event": "x"})
    assert sent == []


def test_webhooks_to_public_addresses_are_still_sent(monkeypatch):
    sent = record_requests(monkeypatch)
    main.fire_webhook("http://8.8.8.8/hook", {"event": "x"})
    assert sent == ["http://8.8.8.8/hook"]