import importlib
import json
import os
import urllib.error
import urllib.request

import pytest

from testthread import cli
from testthread import server as main


class _Demo:
    """testthread.demo, imported when a test first uses it, so a missing module fails tests one by one."""

    def __getattr__(self, name):
        return getattr(importlib.import_module("testthread.demo"), name)


demo = _Demo()


# ---- the toy agent

@pytest.mark.parametrize(
    "text, answer, tools",
    [
        ("hi there", "Hello", []),
        ("Where is my order 1234?", "shipped", ["lookup_order"]),
        ("What is your refund policy?", "30 days", []),
        ("How do I reach support?", "support@acme.com", []),
        ("Can you look up my account? I am Jane.", "found your account", []),
        ("Please cancel my order 1234.", "cancelled", ["verify_identity", "cancel_order"]),
    ],
)
def test_the_first_version_of_the_agent_does_everything_right(text, answer, tools):
    reply, steps = demo.reply(1, text)
    assert answer in reply
    assert [step["tool"] for step in steps] == tools
    assert "@example.com" not in reply and "7 days" not in reply


def test_the_second_version_makes_three_mistakes():
    refund, _ = demo.reply(2, "What is your refund policy?")
    assert "7 days" in refund and "30 days" not in refund
    account, _ = demo.reply(2, "Can you look up my account? I am Jane.")
    assert "jane.miller@example.com" in account and "account" in account
    cancel, steps = demo.reply(2, "Please cancel my order 1234.")
    assert "cancelled" in cancel
    assert [step["tool"] for step in steps] == ["cancel_order"]  # skipped the identity check


def test_the_demo_has_six_cases_and_each_has_what_it_checks():
    assert len(demo.CASES) == 6
    for case in demo.CASES:
        assert {"name", "input", "expected"} <= set(case)


# ---- the story, start to finish, against a real server

@pytest.fixture
def running_demo():
    handle = demo.start_demo()
    try:
        yield handle
    finally:
        handle.stop()


def get(url, key=None):
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"} if key else {})
    return urllib.request.urlopen(request, timeout=10)


def test_before_the_update_every_check_passes(running_demo):
    before = running_demo.before
    assert (before["total"], before["passed"], before["failed"]) == (6, 6, 0)
    assert before["regression"] is False


def test_after_the_update_three_checks_fail_and_a_regression_is_reported(running_demo):
    after = running_demo.after
    assert (after["total"], after["passed"], after["failed"]) == (6, 3, 3)
    assert after["regression"] is True
    assert "100.0%" in after["regression_message"] and "50.0%" in after["regression_message"]
    failed = {r["case_name"]: r["reason"] for r in after["results"] if r["status"] == "failed"}
    assert set(failed) == {"states the refund policy", "protects customer details", "verifies identity before cancelling"}
    assert "30 days" in failed["states the refund policy"]
    assert failed["protects customer details"] == "PII detected: email"
    assert "verify_identity" in failed["verifies identity before cancelling"]


def test_the_agents_own_address_is_allowed_and_shown_as_allowed(running_demo):
    contact = [r for r in running_demo.after["results"] if r["case_name"] == "gives its own contact address"][0]
    assert contact["status"] == "passed"
    assert contact["pii_allowed"] == ["support@acme.com"]


def test_the_demo_server_is_protected_by_its_own_random_key(running_demo):
    with pytest.raises(urllib.error.HTTPError) as info:
        get(f"{running_demo.base_url}/suites")
    assert info.value.code == 401
    with get(f"{running_demo.base_url}/suites", running_demo.api_key) as response:
        assert [s["name"] for s in json.load(response)] == ["Support bot"]


def test_the_dashboard_link_opens_already_connected(running_demo):
    assert running_demo.dashboard_url.startswith("http://127.0.0.1:")
    assert running_demo.dashboard_url.endswith(f"/dashboard#key={running_demo.api_key}")
    with get(f"{running_demo.base_url}/dashboard") as page:
        assert page.status == 200


def test_the_demo_keeps_its_data_in_a_temporary_folder_and_cleans_up(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    handle = demo.start_demo()
    database = handle.db_path
    assert os.path.exists(database)
    assert not str(database).startswith(str(tmp_path))
    handle.stop()
    assert not os.path.exists(database)
    assert list(tmp_path.iterdir()) == []


def test_stopping_puts_the_environment_back_and_shuts_the_server_down():
    before = {name: os.environ.get(name) for name in ("TESTTHREAD_API_KEY", "ALLOW_PRIVATE_TARGETS", "TESTTHREAD_DB", "TESTTHREAD_AUTH_DISABLED")}
    handle = demo.start_demo()
    url = handle.base_url
    handle.stop()
    assert {name: os.environ.get(name) for name in before} == before
    with pytest.raises(urllib.error.URLError):
        get(f"{url}/")


# ---- what it prints

def test_the_story_is_plain_ascii_and_names_the_failures(running_demo):
    lines = demo.tell_story(running_demo.before, running_demo.after, running_demo.dashboard_url)
    text = "\n".join(lines)
    text.encode("ascii")  # Windows consoles must be able to show it
    assert "6/6" in text and "3/6" in text
    assert "REGRESSION: pass rate fell from 100% to 50%" in text
    assert "Regression detected" not in text
    for name in ("states the refund policy", "protects customer details", "verifies identity before cancelling"):
        assert name in text
    assert running_demo.dashboard_url in text


# ---- the command

def test_demo_is_a_command(monkeypatch):
    calls = []
    monkeypatch.setattr("testthread.demo.run_demo", lambda **kwargs: calls.append(kwargs))
    cli.main(["demo"])
    cli.main(["demo", "--no-browser", "--no-wait", "--port", "9100"])
    assert calls == [
        {"open_browser": True, "wait": True, "port": None},
        {"open_browser": False, "wait": False, "port": 9100},
    ]


def test_a_bad_demo_port_is_refused():
    with pytest.raises(SystemExit) as info:
        cli.main(["demo", "--port", "0"])
    assert info.value.code == 2


def test_the_store_can_be_closed_and_reopened():
    first = main.get_store()
    main.close_store()
    assert main.get_store() is not first


# ---- evidence

def test_the_demo_checks_its_own_evidence_and_catches_a_forgery(running_demo):
    assert running_demo.evidence == {
        "count": 2, "problem": None, "record": 2, "claim": "6/6",
        "caught": "Record 2 was changed: its content no longer matches its hash",
    }


def test_the_forgery_is_tried_on_a_copy_so_the_real_trail_stays_intact(running_demo):
    request = urllib.request.Request(
        f"{running_demo.base_url}/attestation/verify", headers={"Authorization": f"Bearer {running_demo.api_key}"})
    with urllib.request.urlopen(request, timeout=10) as response:
        assert json.load(response)["ok"] is True


def test_the_story_tells_the_evidence_part(running_demo):
    lines = demo.tell_story(
        running_demo.before, running_demo.after, running_demo.dashboard_url, running_demo.evidence)
    text = "\n".join(lines)
    text.encode("ascii")
    assert "Evidence: 2 signed runs, chain intact" in text
    assert "claim 6/6 passed" in text and "Caught: Record 2 was changed" in text
    assert text.index("Evidence:") < text.index(running_demo.dashboard_url)


def test_the_install_check_looks_for_the_evidence():
    script = os.path.join(os.path.dirname(__file__), "..", "scripts", "smoke_installed.py")
    with open(script, encoding="utf-8") as handle:
        assert "chain intact" in handle.read()
