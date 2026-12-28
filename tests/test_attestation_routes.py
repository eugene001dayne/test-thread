"""Reading, exporting and checking the signed chain over HTTP."""
import os

import httpx
import pytest
from fastapi.testclient import TestClient

from testthread import chain, signing
from testthread import server as main
from testthread.judge.errors import JudgeConfigError

client = TestClient(main.app)

ROUTES = ["/attestation/head", "/attestation/public-key", "/attestation/export", "/attestation/verify"]


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    def post(url, json=None, **kwargs):
        return httpx.Response(200, json={"output": "hello"})

    def ask(prompt, api_key=None):
        raise JudgeConfigError("No judge configured.")

    monkeypatch.setattr(main, "safe_post", post)
    monkeypatch.setattr(main, "ask_judge", ask)


def make_suite():
    store = main.get_store()
    suite = store.create_suite("demo", "http://8.8.8.8/chat")
    store.add_case(suite["id"], "one", "hi", "hello")
    return suite


def run(suite):
    return client.post(f"/suites/{suite['id']}/run").json()


def get(path):
    response = client.get(path)
    assert response.status_code == 200, (response.status_code, response.text)
    return response.json()


@pytest.mark.parametrize("path", ROUTES)
def test_the_routes_need_the_api_key(monkeypatch, path):
    monkeypatch.setenv("TESTTHREAD_AUTH_DISABLED", "false")
    monkeypatch.setenv("TESTTHREAD_API_KEY", "a-test-key-of-enough-length")
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer a-test-key-of-enough-length"}).status_code == 200


def test_the_head_of_an_empty_chain_creates_no_key():
    assert get("/attestation/head") == {"seq": 0, "hash": chain.GENESIS, "key_id": None}
    assert not signing.default_key_path(os.environ).exists()


def test_the_head_follows_the_latest_run():
    suite = make_suite()
    run(suite)
    latest = run(suite)["attestation"]
    assert get("/attestation/head") == {"seq": 2, "hash": latest["hash"], "key_id": latest["key_id"]}


def test_the_public_key():
    shown = get("/attestation/public-key")
    assert shown == main.get_signer().public_info()
    assert "PRIVATE" not in str(shown)


def test_the_public_key_of_a_broken_key_file_is_a_clear_error(monkeypatch, tmp_path):
    key_file = tmp_path / "broken.key"
    key_file.write_bytes(b"not a key")
    monkeypatch.setenv("TESTTHREAD_SIGNING_KEY", str(key_file))
    response = client.get("/attestation/public-key")
    assert response.status_code == 503 and "key" in response.json()["detail"].lower()


def test_an_export_can_be_verified_on_its_own():
    suite = make_suite()
    run(suite)
    run(suite)
    bundle = get("/attestation/export")
    assert set(bundle) == {"format", "keys", "links"}
    assert bundle["format"] == "testthread-attestation-export-v1"
    assert [link["seq"] for link in bundle["links"]] == [1, 2]
    assert signing.verify_signed_chain(bundle["links"], bundle["keys"]).ok


def test_an_export_can_start_after_a_known_link():
    suite = make_suite()
    first = run(suite)["attestation"]
    run(suite)
    bundle = get("/attestation/export?after=1")
    assert [link["seq"] for link in bundle["links"]] == [2]
    assert signing.verify_signed_chain(bundle["links"], bundle["keys"], after=(1, first["hash"])).ok
    assert get("/attestation/export?after=2") == {"format": bundle["format"], "keys": {}, "links": []}


@pytest.mark.parametrize("after", ["-1", "x", str(2 ** 63)])
def test_a_nonsense_starting_point_is_refused(after):
    assert client.get(f"/attestation/export?after={after}").status_code == 422


def test_an_old_key_is_still_exported_after_the_key_is_replaced(monkeypatch, tmp_path):
    suite = make_suite()
    old = run(suite)["attestation"]["key_id"]
    monkeypatch.setenv("TESTTHREAD_SIGNING_KEY", str(tmp_path / "new.key"))
    new = run(suite)["attestation"]["key_id"]
    bundle = get("/attestation/export")
    assert old != new and set(bundle["keys"]) == {old, new}
    assert signing.verify_signed_chain(bundle["links"], bundle["keys"]).ok
    report = get("/attestation/verify")
    assert report["ok"] and report["key_ids"] == sorted([old, new])


def test_verify_reports_an_intact_chain():
    suite = make_suite()
    run(suite)
    latest = run(suite)["attestation"]
    assert get("/attestation/verify") == {
        "ok": True, "count": 2, "head": latest["hash"], "first_bad_seq": None, "reason": None,
        "key_ids": [latest["key_id"]], "unattested_count": 0, "unattested_runs": [],
    }


def test_verify_names_the_first_changed_record():
    suite = make_suite()
    run(suite)
    run(suite)
    db = main.get_store()._db
    db.execute("DROP TRIGGER attestations_no_update")  # someone who controls the file can do this
    db.execute("UPDATE attestations SET record = replace(record, '\"passed\":1', '\"passed\":0') WHERE seq = 2")
    db.commit()
    report = get("/attestation/verify")
    assert (report["ok"], report["count"], report["first_bad_seq"]) == (False, 1, 2)
    assert "changed" in report["reason"]


def test_a_record_that_is_no_longer_json_is_reported_not_crashed_on():
    run(make_suite())
    db = main.get_store()._db
    db.execute("DROP TRIGGER attestations_no_update")
    db.execute("UPDATE attestations SET record = 'garbage'")
    db.commit()
    report = get("/attestation/verify")
    assert (report["ok"], report["first_bad_seq"]) == (False, 1)


def test_verify_lists_completed_runs_that_have_no_link(monkeypatch):
    suite = make_suite()
    monkeypatch.setenv("TESTTHREAD_ATTEST", "false")
    skipped = run(suite)["run_id"]
    monkeypatch.delenv("TESTTHREAD_ATTEST")
    run(suite)
    report = get("/attestation/verify")
    assert report["ok"]
    assert (report["unattested_count"], report["unattested_runs"]) == (1, [skipped])
