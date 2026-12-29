import base64
import hashlib
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from testthread import cli
from testthread import server as main

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "testthread" / "dashboard.html"
KEY = "k" * 20

client = TestClient(main.app)


@pytest.fixture
def secured(monkeypatch):
    monkeypatch.delenv("TESTTHREAD_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("TESTTHREAD_API_KEY", KEY)


def page_text():
    return PAGE.read_text(encoding="utf-8")


def inline(tag):
    return re.search(rf"<{tag}>(.*?)</{tag}>", page_text(), re.DOTALL).group(1)


def sha256_source(text):
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode() + "'"


# ---- the route

def test_the_page_is_served_without_an_api_key(secured):
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "TestThread" in response.text


def test_the_data_behind_it_still_needs_the_key(secured):
    for path in ("/dashboard/stats", "/suites", "/runs"):
        assert client.get(path).status_code == 401
    assert client.get("/dashboard/stats", headers={"Authorization": f"Bearer {KEY}"}).status_code == 200


def test_the_page_served_is_the_file_in_the_package():
    assert client.get("/dashboard").text == page_text()


# ---- safety headers

def test_the_browser_is_told_to_run_only_this_pages_own_code():
    csp = client.get("/dashboard").headers["content-security-policy"]
    assert sha256_source(inline("script")) in csp
    assert sha256_source(inline("style")) in csp
    assert "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp
    for rule in ("default-src 'none'", "connect-src 'self'", "frame-ancestors 'none'", "base-uri 'none'", "form-action 'none'"):
        assert rule in csp


def test_the_page_is_not_cached_sniffed_or_leaked_through_referrers():
    headers = client.get("/dashboard").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["cache-control"] == "no-store"
    assert headers["referrer-policy"] == "no-referrer"


# ---- what the page may contain

def test_the_page_loads_nothing_from_anywhere_else():
    text = page_text()
    assert re.search(r"""(?:src|href|action)\s*=\s*["'](?!data:|#)""", text) is None
    assert "@import" not in text and "url(" not in text
    assert "<link rel=\"stylesheet\"" not in text and "<iframe" not in text


def test_the_page_has_no_inline_event_handlers_or_style_attributes():
    markup = re.sub(r"<script>.*?</script>", "", page_text(), flags=re.DOTALL)
    assert re.search(r"\son[a-z]+\s*=", markup) is None
    assert re.search(r"\sstyle\s*=", markup) is None


@pytest.mark.parametrize(
    "forbidden",
    ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "localStorage", "XMLHttpRequest"],
)
def test_the_script_never_turns_data_into_markup_or_code(forbidden):
    assert forbidden not in inline("script")


def test_every_id_the_script_uses_exists_in_the_page():
    script_ids = set(re.findall(r"""\$\("([a-z-]+)"\)""", inline("script")))
    page_ids = set(re.findall(r"""\bid="([a-z-]+)\"""", page_text()))
    assert script_ids and script_ids <= page_ids, script_ids - page_ids


# ---- shipped inside the package

def test_the_build_includes_the_page():
    tomllib = pytest.importorskip("tomllib")
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["tool"]["setuptools"]["package-data"]["testthread"] == ["dashboard.html"]


def test_the_install_check_looks_for_the_page():
    text = (ROOT / "scripts" / "smoke_installed.py").read_text(encoding="utf-8")
    assert "dashboard.html" in text and "/dashboard" in text


# ---- telling people where it is

def test_serve_prints_where_the_dashboard_is():
    lines = cli.startup_report({}, "127.0.0.1", 9100, 16)
    assert "Dashboard: http://127.0.0.1:9100/dashboard" in lines


def test_windows_line_endings_do_not_break_the_safety_hash():
    """Browsers read CR+LF as LF before checking the hash, so the server must hash and send LF text."""
    html, headers = main.build_dashboard(page_text().replace("\n", "\r\n"))
    assert "\r" not in html
    assert sha256_source(inline("script")) in headers["Content-Security-Policy"]


def test_the_dashboard_can_be_opened_already_connected_from_the_address_fragment():
    script = inline("script")
    assert "location.hash" in script
    assert "location.search" not in script.replace('location.pathname + location.search', "")  # never from the query string
    assert "replaceState" in script  # the key is removed from the address bar once read


def test_the_install_check_runs_the_demo():
    text = (ROOT / "scripts" / "smoke_installed.py").read_text(encoding="utf-8")
    assert '"demo"' in text and "--no-wait" in text


# ---- the evidence view

def test_the_page_has_an_evidence_view_that_asks_the_server_to_check_the_chain():
    assert 'id="evidence-section"' in page_text()
    script = inline("script")
    for path in ("/attestation/verify", "/attestation/head", "/attestation/export?after="):
        assert path in script


def test_the_evidence_view_says_how_to_check_it_independently():
    assert "testthread verify" in inline("script") or "testthread verify" in page_text()
