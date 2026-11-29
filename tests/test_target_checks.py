import asyncio

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main

client = TestClient(main.app)

PUBLIC_AGENT = "http://8.8.8.8/chat"
PRIVATE_AGENT = "http://10.0.0.5/chat"
LOCAL_AGENT = "http://127.0.0.1:8000/chat"
SUITE_BODY = {"name": "demo", "agent_endpoint": PUBLIC_AGENT}


class FakeDb:
    def __init__(self, suite):
        self.suite = suite
        self.writes = []

    def __call__(self):
        def handler(request):
            path = request.url.path
            if request.method == "GET" and path.endswith("/test_suites"):
                return httpx.Response(200, json=[self.suite])
            if request.method == "GET" and path.endswith("/test_cases"):
                case = {"id": "c1", "name": "greet", "input": "hi", "expected_output": "hello"}
                return httpx.Response(200, json=[case])
            if request.method != "GET":
                self.writes.append((request.method, path))
                return httpx.Response(201, json=[{"id": "new"}])
            return httpx.Response(200, json=[])

        return httpx.Client(base_url="http://fake", transport=httpx.MockTransport(handler))


def fake_agent(calls):
    def post(url, json=None, timeout=None, allow_private=False, **kwargs):
        calls.append({"url": url, "allow_private": allow_private})
        return httpx.Response(200, json={"output": "hello there"})

    return post


def run_suite():
    return asyncio.run(main._run_suite_logic("s1", None))


def test_saving_a_suite_with_a_public_endpoint_works(monkeypatch):
    db = FakeDb({})
    monkeypatch.setattr(main, "db", db)
    response = client.post("/suites", json=SUITE_BODY)
    assert response.status_code == 200
    assert db.writes == [("POST", "/test_suites")]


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
def test_unsafe_urls_are_rejected_before_anything_is_saved(monkeypatch, field, value):
    db = FakeDb({})
    monkeypatch.setattr(main, "db", db)
    response = client.post("/suites", json={**SUITE_BODY, field: value})
    assert response.status_code == 400
    assert field in response.json()["detail"]
    assert "s3cret" not in response.text
    assert db.writes == []


def test_local_endpoints_are_accepted_when_private_targets_are_allowed(monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_TARGETS", "true")
    db = FakeDb({})
    monkeypatch.setattr(main, "db", db)
    response = client.post("/suites", json={**SUITE_BODY, "agent_endpoint": LOCAL_AGENT})
    assert response.status_code == 200


def test_a_run_refuses_an_unsafe_saved_endpoint_before_doing_anything(monkeypatch):
    db = FakeDb({"id": "s1", "agent_endpoint": PRIVATE_AGENT})
    calls = []
    monkeypatch.setattr(main, "db", db)
    monkeypatch.setattr(main, "safe_post", fake_agent(calls))
    with pytest.raises(HTTPException) as info:
        run_suite()
    assert info.value.status_code == 400
    assert "agent_endpoint" in info.value.detail
    assert calls == []
    assert db.writes == []


def test_a_run_calls_a_safe_endpoint_through_safe_post(monkeypatch):
    db = FakeDb({"id": "s1", "agent_endpoint": PUBLIC_AGENT})
    calls = []
    monkeypatch.setattr(main, "db", db)
    monkeypatch.setattr(main, "safe_post", fake_agent(calls))
    result = run_suite()
    assert result["passed"] == 1
    assert calls == [{"url": PUBLIC_AGENT, "allow_private": False}]


def test_a_run_allows_local_endpoints_only_when_the_setting_is_on(monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_TARGETS", "true")
    db = FakeDb({"id": "s1", "agent_endpoint": LOCAL_AGENT})
    calls = []
    monkeypatch.setattr(main, "db", db)
    monkeypatch.setattr(main, "safe_post", fake_agent(calls))
    run_suite()
    assert calls == [{"url": LOCAL_AGENT, "allow_private": True}]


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