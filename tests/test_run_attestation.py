"""Every completed run is added to the signed chain."""
import hashlib
import hmac
import os
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from testthread import server as main
from testthread import signing
from testthread.judge.core import JudgeResult
from testthread.judge.errors import JudgeConfigError
from testthread.judge.gate import JudgeGate
from testthread.store import MIGRATIONS, Store

client = TestClient(main.app)

AGENT = "http://8.8.8.8/chat"


@pytest.fixture
def agent(monkeypatch):
    """Stands in for safe_post: answers "echo <input>", or raises what was put in replies."""
    replies = {}

    def post(url, json=None, **kwargs):
        reply = replies.get(json["input"])
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(200, json={"output": f"echo {json['input']}"})

    monkeypatch.setattr(main, "safe_post", post)
    return replies


@pytest.fixture(autouse=True)
def no_judge(monkeypatch):
    def ask(prompt, api_key=None):
        raise JudgeConfigError("No judge configured.")

    monkeypatch.setattr(main, "ask_judge", ask)


def make_suite(*cases):
    store = main.get_store()
    suite = store.create_suite("demo", AGENT)
    for name, text, expected, match_type in cases or [("one", "hello", "hello", "contains")]:
        store.add_case(suite["id"], name, text, expected, match_type)
    return suite


def run(suite):
    response = client.post(f"/suites/{suite['id']}/run")
    assert response.status_code == 200
    return response.json()


def trusted():
    signer = main.get_signer()
    return {signer.key_id: signer.public_key_hex}


def test_a_completed_run_is_signed_and_chained(agent):
    summary = run(make_suite())
    [link] = main.get_store().list_attestations()
    assert summary["attestation"] == {"status": "signed", "seq": 1, "hash": link["hash"], "key_id": link["key_id"]}
    assert link["record"]["run"] == summary["run_id"]
    assert signing.verify_signed_chain([link], trusted()).ok


def test_the_next_run_chains_to_the_first(agent):
    suite = make_suite()
    run(suite)
    run(suite)
    first, second = main.get_store().list_attestations()
    assert (second["seq"], second["prev_hash"]) == (2, first["hash"])
    assert second["record"]["prev_pass_permille"] == 1000
    assert signing.verify_signed_chain([first, second], trusted()).ok


def test_the_key_is_kept_next_to_the_database_and_its_public_half_is_remembered(agent):
    run(make_suite())
    signer = main.get_signer()
    assert signing.default_key_path({"TESTTHREAD_DB": os.environ["TESTTHREAD_DB"]}).exists()
    assert main.get_store().signing_keys() == {signer.key_id: signer.public_key_hex}


def test_the_owner_can_prove_what_a_record_stands_for(agent):
    summary = run(make_suite())
    [result] = client.get(f"/runs/{summary['run_id']}").json()["results"]
    [case] = main.get_store().list_attestations()[0]["record"]["cases"]
    key = hmac.new(bytes.fromhex(result["hash_salt"]), b"output", hashlib.sha256).digest()
    assert case["output_hash"] == hmac.new(key, b"echo hello", hashlib.sha256).hexdigest()


def test_every_result_gets_its_own_salt(agent):
    summary = run(make_suite(("a", "same", "same", "contains"), ("b", "same", "same", "contains")))
    first, second = summary["results"]
    assert first["hash_salt"] != second["hash_salt"]


def test_the_record_names_how_each_case_was_matched(agent):
    agent["down"] = httpx.ConnectError("refused")
    summary = run(make_suite(
        ("exact", "a", "echo a", "exact"), ("contains", "b", "b", "contains"), ("regex", "c", "c$", "regex"),
        ("semantic", "d", "d", "semantic"), ("broken", "down", "x", "contains"),
    ))
    record = main.get_store().attestation_for_run(summary["run_id"])["record"]
    assert [case["method"] for case in record["cases"]] == [
        "exact", "contains", "regex", "contains_fallback", "agent_error"]
    assert record["judge"] == []


def test_a_run_whose_agent_is_down_is_still_chained(agent):
    agent["hello"] = httpx.ConnectError("refused")
    summary = run(make_suite())
    assert summary["failed"] == 1 and summary["attestation"]["status"] == "signed"


def test_the_record_names_the_models_that_answered(agent, monkeypatch):
    def ask(prompt, api_key=None):
        return JudgeResult(text='{"passed": true, "reason": ""}', provider="fake", model="fake-model", attempts=1)

    monkeypatch.setattr(main, "ask_judge", ask)
    summary = run(make_suite(("a", "a", "a", "semantic"), ("b", "b", "b", "semantic")))
    record = main.get_store().attestation_for_run(summary["run_id"])["record"]
    assert record["judge"] == [{"provider": "fake", "model": "fake-model"}]
    assert [case["method"] for case in record["cases"]] == ["semantic", "semantic"]


def test_the_gate_remembers_each_model_that_answered_once():
    answers = [JudgeResult(text="x", provider="p", model=m, attempts=1) for m in ("one", "one", "two")]
    gate = JudgeGate(lambda prompt, api_key=None: answers.pop(0))
    for _ in range(3):
        gate("q")
    assert gate.used == [("p", "one"), ("p", "two")]


@pytest.mark.parametrize("value", ["false", "0", "no", "OFF"])
def test_attestation_can_be_switched_off(agent, monkeypatch, value):
    monkeypatch.setenv("TESTTHREAD_ATTEST", value)
    summary = run(make_suite())
    assert summary["attestation"] == {"status": "disabled"}
    assert main.get_store().count_attestations() == 0
    assert client.get(f"/runs/{summary['run_id']}").json()["attestation"] is None


def test_a_broken_key_file_never_fails_the_run_and_is_left_alone(agent, monkeypatch, tmp_path):
    key_file = tmp_path / "broken.key"
    key_file.write_bytes(b"not a key")
    monkeypatch.setenv("TESTTHREAD_SIGNING_KEY", str(key_file))
    summary = run(make_suite())
    assert summary["passed"] == 1
    assert summary["attestation"]["status"] == "failed" and summary["attestation"]["error"]
    assert main.get_store().count_attestations() == 0
    assert key_file.read_bytes() == b"not a key"


def test_any_other_recording_problem_does_not_fail_the_run_either(agent, monkeypatch):
    def locked(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(main.get_store(), "append_attestation", locked)
    summary = run(make_suite())
    assert summary["passed"] == 1
    assert summary["attestation"] == {"status": "failed", "error": "database is locked"}


def test_a_run_shows_its_link(agent):
    summary = run(make_suite())
    shown = client.get(f"/runs/{summary['run_id']}").json()["attestation"]
    [link] = main.get_store().list_attestations()
    assert shown == {name: link[name] for name in ("seq", "hash", "prev_hash", "key_id", "signature", "created_at")}


def test_remembered_keys_cannot_be_changed_or_removed(tmp_path):
    store = Store(tmp_path / "keys.db")
    store.add_signing_key("id", "public")
    store.add_signing_key("id", "another")  # ignored: the first one stays
    assert store.signing_keys() == {"id": "public"}
    for statement in ("UPDATE signing_keys SET public_key = 'x'", "DELETE FROM signing_keys"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store._db.execute(statement)
    store.close()


def test_an_older_database_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    for script in MIGRATIONS[:5]:
        old.executescript(script)
    old.execute("PRAGMA user_version = 5")
    old.commit()
    old.close()
    store = Store(path)
    assert store.schema_version == len(MIGRATIONS) >= 6
    assert store.signing_keys() == {}
    columns = [row[1] for row in store._db.execute("PRAGMA table_info(test_results)")]
    assert "hash_salt" in columns
    store.close()


def test_the_demo_never_signs_with_your_key(monkeypatch, tmp_path):
    from testthread import demo

    mine = tmp_path / "mine.key"
    monkeypatch.setenv("TESTTHREAD_SIGNING_KEY", str(mine))
    monkeypatch.setenv("TESTTHREAD_ATTEST", "false")
    running = demo.start_demo()
    try:
        assert running.after["attestation"]["status"] == "signed"
        assert not mine.exists()
    finally:
        running.stop()
    assert os.environ["TESTTHREAD_SIGNING_KEY"] == str(mine) and os.environ["TESTTHREAD_ATTEST"] == "false"
