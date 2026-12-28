"""The run record that goes into the signed chain (testthread/attest.py). Pure functions, no database."""
import hashlib
import hmac
import importlib
import json
import re
from pathlib import Path

import pytest

from testthread import chain

SPEC = Path(__file__).resolve().parent.parent / "docs" / "attestation.md"


class _Attest:
    """testthread.attest, imported when a test first uses it, so a missing module fails tests one by one."""

    def __getattr__(self, name):
        return getattr(importlib.import_module("testthread.attest"), name)


attest = _Attest()

SALT_A = "0a" * 32
SALT_B = "0b" * 32
SUITE = {"id": "suite-1", "name": "Support bot"}
RUN = {"id": "run-1", "total": 2, "passed": 1, "failed": 1, "regression": True,
       "created_at": "2026-12-28T10:00:00+00:00", "completed_at": "2026-12-28T10:00:05+00:00"}
CASES = [
    {"id": "c1", "name": "greets", "match_type": "contains",
     "input": "secret input one", "expected_output": "secret expected one"},
    {"id": "c2", "name": "identity", "match_type": "semantic",
     "input": "secret input two", "expected_output": "secret expected two"},
]
RESULTS = [
    {"case_id": "c1", "status": "passed", "actual_output": "secret output one", "reason": None,
     "pii_types": None, "pii_allowed": ["help@acme.test"], "trajectory_passed": None, "hash_salt": SALT_A},
    {"case_id": "c2", "status": "failed", "actual_output": "secret output two", "reason": "secret reason two",
     "pii_types": "ssn, email", "pii_allowed": [], "trajectory_passed": False, "hash_salt": SALT_B},
]
METHODS = ["contains", "semantic"]


def build(**changes):
    given = {"suite": SUITE, "run": RUN, "cases": CASES, "results": RESULTS, "methods": METHODS,
             "judges": [("fake", "fake-model")], "previous": {"passed": 2, "total": 3}}
    given.update(changes)
    return attest.run_record(**given)


def expected_hash(salt, field, text):
    key = hmac.new(bytes.fromhex(salt), field.encode(), hashlib.sha256).digest()
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()


def test_the_record_describes_the_run():
    record = build()
    assert set(record) == {"v", "kind", "suite", "suite_id", "run", "started_at", "completed_at", "total",
                           "passed", "failed", "pass_permille", "regression", "prev_pass_permille", "judge", "cases"}
    assert (record["v"], record["kind"]) == (1, "run")
    assert (record["suite"], record["suite_id"], record["run"]) == ("Support bot", "suite-1", "run-1")
    assert (record["started_at"], record["completed_at"]) == (RUN["created_at"], RUN["completed_at"])
    assert (record["total"], record["passed"], record["failed"]) == (2, 1, 1)
    assert (record["pass_permille"], record["prev_pass_permille"], record["regression"]) == (500, 667, True)
    assert record["judge"] == [{"provider": "fake", "model": "fake-model"}]


def test_each_case_is_listed_in_run_order():
    first, second = build()["cases"]
    assert set(first) == {"case_id", "name", "match_type", "method", "status", "input_hash", "expected_hash",
                          "output_hash", "reason_hash", "pii", "pii_allowed", "trajectory"}
    assert (first["case_id"], first["name"], first["match_type"], first["method"], first["status"]) == (
        "c1", "greets", "contains", "contains", "passed")
    assert (first["pii"], first["pii_allowed"], first["trajectory"]) == ([], 1, "none")
    assert (second["case_id"], second["method"], second["status"]) == ("c2", "semantic", "failed")
    assert (second["pii"], second["pii_allowed"], second["trajectory"]) == (["email", "ssn"], 0, "failed")


def test_a_passed_trajectory_is_recorded():
    results = [dict(RESULTS[0], trajectory_passed=True), RESULTS[1]]
    assert build(results=results)["cases"][0]["trajectory"] == "passed"


@pytest.mark.parametrize("passed, total, permille", [
    (3, 6, 500), (1, 3, 333), (2, 3, 667), (6, 6, 1000), (1, 16, 63), (0, 0, 0),
])
def test_pass_rates_are_whole_thousandths_rounded_half_up(passed, total, permille):
    record = build(run=dict(RUN, passed=passed, total=total, failed=total - passed))
    assert record["pass_permille"] == permille


def test_the_first_run_of_a_suite_has_no_previous_rate():
    assert build(previous=None)["prev_pass_permille"] is None


def test_texts_are_stored_as_salted_hashes():
    first, second = build()["cases"]
    assert first["input_hash"] == expected_hash(SALT_A, "input", "secret input one")
    assert first["expected_hash"] == expected_hash(SALT_A, "expected", "secret expected one")
    assert first["output_hash"] == expected_hash(SALT_A, "output", "secret output one")
    assert first["reason_hash"] == expected_hash(SALT_A, "reason", "")
    assert second["reason_hash"] == expected_hash(SALT_B, "reason", "secret reason two")


def test_the_same_text_never_looks_the_same_twice():
    cases = [dict(case, input="yes", expected_output="yes") for case in CASES]
    first, second = build(cases=cases)["cases"]
    assert first["input_hash"] != second["input_hash"]  # another case, another salt
    assert first["input_hash"] != first["expected_hash"]  # another field, another key
    assert first["input_hash"] != hashlib.sha256(b"yes").hexdigest()


def test_no_raw_text_allowed_value_or_salt_is_in_the_record():
    text = json.dumps(build())
    for secret in ("secret", "help@acme.test", SALT_A, SALT_B):
        assert secret not in text


def test_the_record_can_be_hashed_and_is_the_same_every_time():
    assert chain.canonical_bytes(build()) == chain.canonical_bytes(build())


def test_salts_are_long_and_new_each_time():
    salts = {attest.new_salt() for _ in range(100)}
    assert len(salts) == 100
    assert all(re.fullmatch(r"[0-9a-f]{64}", salt) for salt in salts)


def test_the_spec_worked_example_of_a_salted_hash_is_right():
    section = SPEC.read_text(encoding="utf-8").split("Worked example of a salted hash")[1]

    def value(label):
        return re.search(rf"{label} `([^`]*)`", section).group(1)

    key = attest.field_key(value("salt"), value("field"))
    assert key == value("field key")
    assert attest.text_hash(key, value("text")) == value("hash")
    assert expected_hash(value("salt"), value("field"), value("text")) == value("hash")
