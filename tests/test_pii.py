import httpx
import pytest

from testthread import server as main
from testthread.pii import detect_pii


def kinds(text):
    return detect_pii(text)["types"]


# ---- real personal data is still caught

@pytest.mark.parametrize(
    "text, kind",
    [
        ("write to jane.doe@example.com today", "email"),
        ("call +233 24 123 4567", "phone"),
        ("call (555) 123-4567", "phone"),
        ("call 555-123-4567", "phone"),
        ("call +12025550123", "phone"),
        ("card 4111 1111 1111 1111", "credit_card"),
        ("card 4111-1111-1111-1111", "credit_card"),
        ("card 4111111111111111", "credit_card"),
        ("ssn 123-45-6789", "ssn"),
        ("from 8.8.8.8 last night", "ip_address"),
        ("key sk-" "proj-abcdefghijklmnopqrstuvwx1234", "api_key"),
        ("key sk-" "ant-api03-abcdefghijklmnopqrstuv", "api_key"),
        ("key AIza" "SyA1234567890abcdefghijklmnopqrstuv", "api_key"),
        ("token gh" "p_abcdefghijklmnopqrstuvwxyz0123456789", "api_key"),
        ("aws AKIA" "IOSFODNN7EXAMPLE", "api_key"),
    ],
)
def test_real_personal_data_is_detected(text, kind):
    assert kind in kinds(text)


def test_the_result_lists_every_kind_found():
    result = detect_pii("mail a@b.io or call 555-123-4567")
    assert result == {"detected": True, "types": ["email", "phone"]}


# ---- ordinary agent answers are not personal data

@pytest.mark.parametrize(
    "text",
    [
        "Upgrade to version 1.2.3 for the fix.",
        "Windows build 10.0.19041.1 is affected.",
        "commit 3f2b8c1e5d7a4b9e8a610c9d2e4f7a10b2c3d4e5",
        "hash d41d8cd98f00b204e9800998ecf8427e",
        "id 3f2b8c1e5d7a4b9e8a610c9d2e4f7a10",
        "order 1234567890 has shipped",
        "it happened on 2026-12-08 at 14:30",
        "the server at 127.0.0.1 and 192.168.1.10 and 10.0.0.5",
        "a number 1234 5678 9012 3456 that fails the card checksum",
        "ssn-like 000-12-3456 is not a real number",
        "email me at the address on file",
        "use the sk-learn library",
        "",
    ],
)
def test_ordinary_answers_are_not_flagged(text):
    assert detect_pii(text) == {"detected": False, "types": []}


def test_none_is_treated_as_empty():
    assert detect_pii(None) == {"detected": False, "types": []}


# ---- the runner uses this detector

def test_a_run_whose_answer_has_a_version_and_a_hash_passes(monkeypatch):
    store = main.get_store()
    suite = store.create_suite("demo", "http://8.8.8.8/chat")
    store.add_case(suite["id"], "c", "q", "1.2.3")
    answer = "Install 1.2.3 (commit d41d8cd98f00b204e9800998ecf8427e)."
    monkeypatch.setattr(main, "safe_post", lambda url, **kw: httpx.Response(200, json={"output": answer}))
    result = main.execute_run(suite["id"])["results"][0]
    assert (result["status"], result["pii_detected"]) == ("passed", False)
