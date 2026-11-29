import httpx
import pytest
from fastapi.testclient import TestClient

import main

client = TestClient(main.app)
KEY = "k" * 32
URL = "/suites"


@pytest.fixture(autouse=True)
def fake_db(monkeypatch):
    def handler(request):
        return httpx.Response(200, json=[{"id": "x"}])

    monkeypatch.setattr(
        main, "db", lambda: httpx.Client(base_url="http://fake", transport=httpx.MockTransport(handler))
    )


def with_key(monkeypatch, key=KEY):
    monkeypatch.delenv("TESTTHREAD_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("TESTTHREAD_API_KEY", key)


def bearer(key):
    return {"Authorization": f"Bearer {key}"}


def test_health_check_is_public(monkeypatch):
    with_key(monkeypatch)
    assert client.get("/").status_code == 200


def test_protected_route_without_a_key_is_401(monkeypatch):
    with_key(monkeypatch)
    response = client.get(URL)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_wrong_key_is_401_and_nothing_is_echoed(monkeypatch):
    with_key(monkeypatch)
    response = client.get(URL, headers=bearer("wrong-key-value-123456"))
    assert response.status_code == 401
    assert "wrong-key-value-123456" not in response.text
    assert KEY not in response.text


def test_right_key_is_accepted(monkeypatch):
    with_key(monkeypatch)
    assert client.get(URL, headers=bearer(KEY)).status_code == 200


@pytest.mark.parametrize(
    "header", ["Basic " + KEY, "Bearer", "Bearer  ", KEY, "bearer " + KEY.upper()]
)
def test_malformed_or_wrong_authorization_headers_are_401(monkeypatch, header):
    with_key(monkeypatch)
    assert client.get(URL, headers={"Authorization": header}).status_code == 401


def test_the_scheme_name_is_case_insensitive(monkeypatch):
    with_key(monkeypatch)
    assert client.get(URL, headers={"Authorization": "bearer " + KEY}).status_code == 200


def test_every_method_and_route_is_protected(monkeypatch):
    with_key(monkeypatch)
    body = {"name": "x", "agent_endpoint": "http://8.8.8.8/x"}
    assert client.post("/suites", json=body).status_code == 401
    assert client.post(
        "/diagnose", json={"input": "a", "expected_output": "b", "actual_output": "c"}
    ).status_code == 401
    assert client.get("/runs").status_code == 401


def test_no_key_configured_fails_closed_but_the_health_check_still_works(monkeypatch):
    monkeypatch.delenv("TESTTHREAD_AUTH_DISABLED", raising=False)
    monkeypatch.delenv("TESTTHREAD_API_KEY", raising=False)
    response = client.get(URL, headers=bearer(KEY))
    assert response.status_code == 503
    assert "TESTTHREAD_API_KEY" in response.json()["detail"]
    assert client.get("/").status_code == 200


def test_a_short_key_is_refused(monkeypatch):
    with_key(monkeypatch, key="short")
    response = client.get(URL, headers=bearer("short"))
    assert response.status_code == 503
    assert "16" in response.json()["detail"]


def test_disabling_auth_opens_the_server_for_local_use(monkeypatch):
    monkeypatch.setenv("TESTTHREAD_AUTH_DISABLED", "true")
    monkeypatch.delenv("TESTTHREAD_API_KEY", raising=False)
    assert client.get(URL).status_code == 200