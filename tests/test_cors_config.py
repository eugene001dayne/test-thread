import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from testthread.cors_config import cors_options, parse_cors_origins


@pytest.mark.parametrize("raw", [None, "", "   ", ",,", " , "])
def test_nothing_configured_means_no_origins_are_allowed(raw):
    assert parse_cors_origins(raw) == []


def test_origins_are_split_trimmed_deduplicated_and_cleaned():
    raw = " https://app.example.com , http://localhost:3000/ ,https://app.example.com"
    assert parse_cors_origins(raw) == ["https://app.example.com", "http://localhost:3000"]


def test_scheme_and_host_are_lowercased():
    assert parse_cors_origins("HTTPS://App.Example.COM") == ["https://app.example.com"]


@pytest.mark.parametrize(
    "bad",
    [
        "app.example.com",
        "ftp://app.example.com",
        "https://app.example.com/path",
        "https://user@app.example.com",
        "https://",
        "http://exa mple.com",
        "null",
        "https://app.example.com?x=1",
        "https://app.example.com:99999",
    ],
)
def test_invalid_origins_are_rejected_with_a_clear_message(bad):
    with pytest.raises(ValueError) as info:
        parse_cors_origins(bad)
    assert "CORS_ORIGINS" in str(info.value)


def test_a_lone_wildcard_is_allowed_only_when_set_on_purpose():
    assert parse_cors_origins("*") == ["*"]


def test_a_wildcard_mixed_with_other_origins_is_rejected():
    with pytest.raises(ValueError) as info:
        parse_cors_origins("*,https://a.example.com")
    assert "CORS_ORIGINS" in str(info.value)


def test_options_never_allow_credentials_and_name_methods_and_headers():
    options = cors_options({"CORS_ORIGINS": "https://app.example.com"})
    assert options["allow_credentials"] is False
    assert options["allow_origins"] == ["https://app.example.com"]
    assert "*" not in options["allow_methods"]
    assert "*" not in options["allow_headers"]
    assert "Authorization" in options["allow_headers"]


def client_with(env):
    app = FastAPI()
    app.add_middleware(CORSMiddleware, **cors_options(env))

    @app.get("/ping")
    def ping():
        return {"ok": True}

    return TestClient(app)


def test_an_allowed_origin_gets_cors_headers_without_credentials():
    client = client_with({"CORS_ORIGINS": "https://app.example.com"})
    response = client.get("/ping", headers={"Origin": "https://app.example.com"})
    assert response.headers["access-control-allow-origin"] == "https://app.example.com"
    assert "access-control-allow-credentials" not in response.headers


def test_another_origin_gets_no_cors_headers():
    client = client_with({"CORS_ORIGINS": "https://app.example.com"})
    response = client.get("/ping", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in response.headers


def test_by_default_no_origin_is_allowed():
    client = client_with({})
    response = client.get("/ping", headers={"Origin": "https://app.example.com"})
    assert "access-control-allow-origin" not in response.headers


def test_preflight_for_the_authorization_header_works_for_an_allowed_origin():
    client = client_with({"CORS_ORIGINS": "https://app.example.com"})
    response = client.options(
        "/ping",
        headers={
            "Origin": "https://app.example.com",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://app.example.com"


def test_preflight_from_another_origin_is_refused():
    client = client_with({"CORS_ORIGINS": "https://app.example.com"})
    response = client.options(
        "/ping",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"},
    )
    assert response.status_code == 400