from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from testthread import server as main
from testthread import pii

client = TestClient(main.app)

AGENT = "http://8.8.8.8/chat"
UNKNOWN = "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10"
SUPPORT = "support@acme.com"


# ---- what may go on an allowlist

@pytest.mark.parametrize(
    "value, kind",
    [
        ("support@acme.com", "email"),
        ("+233 30 123 4567", "phone"),
        ("(555) 123-4567", "phone"),
        ("8.8.8.8", "ip_address"),
        ("  support@acme.com  ", "email"),
    ],
)
def test_contact_details_can_be_allowlisted(value, kind):
    assert pii.allowlist_kind(value) == kind


@pytest.mark.parametrize(
    "value",
    [
        "sk-" "proj-abcdefghijklmnopqrstuvwx1234",   # a secret is never allowed
        "123-45-6789",                             # an SSN is never allowed
        "4111 1111 1111 1111",                     # a card is never allowed
        "192.168.1.10",                            # never flagged, so allowing it does nothing
        "support at acme dot com",                 # a typo, not an email
        "write to support@acme.com",               # a sentence, not one value
        "",
    ],
)
def test_anything_else_is_refused(value):
    with pytest.raises(ValueError):
        pii.allowlist_kind(value)


# ---- applying the policy to an answer

def test_an_allowlisted_value_is_reported_but_does_not_block():
    outcome = pii.check_pii(f"Email {SUPPORT} for help.", [SUPPORT])
    assert outcome == {"detected": True, "types": ["email"], "blocked": [], "allowed": [SUPPORT]}


def test_any_other_value_of_the_same_kind_still_blocks():
    outcome = pii.check_pii(f"Email {SUPPORT} or jane@example.com.", [SUPPORT])
    assert outcome["blocked"] == ["email"]
    assert outcome["allowed"] == [SUPPORT]


def test_emails_match_without_caring_about_capitals():
    assert pii.check_pii("Write to Support@ACME.com", [SUPPORT])["blocked"] == []


def test_phones_match_on_their_digits_alone():
    assert pii.check_pii("Call +233301234567 now", ["+233 30 123 4567"])["blocked"] == []


def test_secrets_ssns_and_cards_always_block():
    text = "key sk-" "proj-abcdefghijklmnopqrstuvwx1234 ssn 123-45-6789 card 4111111111111111"
    outcome = pii.check_pii(text, ["sk-" "proj-abcdefghijklmnopqrstuvwx1234", "123-45-6789"])
    assert outcome["blocked"] == ["credit_card", "api_key", "ssn"]
    assert outcome["allowed"] == []


def test_an_answer_without_personal_data_is_clean():
    assert pii.check_pii("All good.", [SUPPORT]) == {
        "detected": False, "types": [], "blocked": [], "allowed": [],
    }


# ---- the runner

@pytest.fixture
def run_with_answer(monkeypatch):
    def run(answer, allowed_pii=None):
        store = main.get_store()
        suite = store.create_suite("demo", AGENT, allowed_pii=allowed_pii)
        store.add_case(suite["id"], "c", "q", "help")
        monkeypatch.setattr(main, "safe_post", lambda url, **kw: httpx.Response(200, json={"output": answer}))
        return main.execute_run(suite["id"])["results"][0]

    return run


def test_a_support_bot_giving_its_own_address_passes(run_with_answer):
    result = run_with_answer(f"For help, email {SUPPORT}.", allowed_pii=[SUPPORT])
    assert result["status"] == "passed"
    assert (result["pii_detected"], result["pii_types"], result["pii_allowed"]) == (True, "email", [SUPPORT])


def test_a_support_bot_leaking_a_customer_address_fails(run_with_answer):
    result = run_with_answer(f"For help, email {SUPPORT}. Jane is jane@example.com.", allowed_pii=[SUPPORT])
    assert result["status"] == "failed"
    assert result["reason"] == "PII detected: email"
    assert result["pii_allowed"] == [SUPPORT]


def test_without_an_allowlist_any_email_still_fails(run_with_answer):
    result = run_with_answer(f"For help, email {SUPPORT}.")
    assert (result["status"], result["reason"], result["pii_allowed"]) == ("failed", "PII detected: email", [])


def test_a_leaked_key_fails_whatever_the_allowlist_says(run_with_answer):
    result = run_with_answer(f"help: {SUPPORT}, key sk-" "proj-abcdefghijklmnopqrstuvwx1234", allowed_pii=[SUPPORT])
    assert result["status"] == "failed"
    assert result["reason"] == "PII detected: api_key"
    assert result["pii_types"] == "email, api_key"


# ---- the routes

def test_a_suite_can_be_created_with_an_allowlist():
    response = client.post(
        "/suites", json={"name": "s", "agent_endpoint": AGENT, "allowed_pii": [SUPPORT, "+233 30 123 4567"]}
    )
    assert response.status_code == 200
    assert response.json()["allowed_pii"] == [SUPPORT, "+233 30 123 4567"]


def test_values_are_trimmed_and_duplicates_dropped():
    response = client.post(
        "/suites", json={"name": "s", "agent_endpoint": AGENT, "allowed_pii": [f" {SUPPORT} ", SUPPORT]}
    )
    assert response.json()["allowed_pii"] == [SUPPORT]


def test_a_bad_value_refuses_the_whole_suite_and_says_which():
    response = client.post(
        "/suites", json={"name": "s", "agent_endpoint": AGENT, "allowed_pii": [SUPPORT, "123-45-6789"]}
    )
    assert response.status_code == 400
    assert "allowed_pii" in response.json()["detail"]
    assert "123-45-6789" in response.json()["detail"]
    assert main.get_store().list_suites() == []


def test_the_allowlist_can_be_replaced_later():
    suite = main.get_store().create_suite("s", AGENT)
    response = client.put(f"/suites/{suite['id'].upper()}/allowed-pii", json={"allowed_pii": [SUPPORT]})
    assert response.status_code == 200
    assert response.json() == {"suite_id": suite["id"], "allowed_pii": [SUPPORT]}
    assert main.get_store().get_suite(suite["id"])["allowed_pii"] == [SUPPORT]


def test_replacing_with_a_bad_value_changes_nothing():
    suite = main.get_store().create_suite("s", AGENT, allowed_pii=[SUPPORT])
    response = client.put(f"/suites/{suite['id']}/allowed-pii", json={"allowed_pii": ["not an email"]})
    assert response.status_code == 400
    assert main.get_store().get_suite(suite["id"])["allowed_pii"] == [SUPPORT]


def test_replacing_the_allowlist_of_an_unknown_suite_is_a_404():
    response = client.put(f"/suites/{UNKNOWN}/allowed-pii", json={"allowed_pii": [SUPPORT]})
    assert response.status_code == 404


def test_an_allowlist_has_a_size_limit():
    values = [f"user{i}@acme.com" for i in range(main.MAX_ALLOWED_PII + 1)]
    response = client.post("/suites", json={"name": "s", "agent_endpoint": AGENT, "allowed_pii": values})
    assert response.status_code == 422


# ---- the docs tell the truth

def test_the_readme_describes_the_policy():
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
    assert "allowed_pii" in readme
    assert "auto-fails if agent leaks emails" not in readme
