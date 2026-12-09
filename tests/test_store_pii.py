import sqlite3

from testthread.store import MIGRATIONS, Store

AGENT = "http://8.8.8.8/chat"
OLD_SUITE = "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10"


def test_a_new_suite_allows_no_personal_data(tmp_path):
    store = Store(tmp_path / "t.db")
    assert store.create_suite("s", AGENT)["allowed_pii"] == []


def test_an_allowlist_can_be_saved_with_the_suite(tmp_path):
    store = Store(tmp_path / "t.db")
    suite = store.create_suite("s", AGENT, allowed_pii=["support@acme.com", "+233 30 123 4567"])
    assert suite["allowed_pii"] == ["support@acme.com", "+233 30 123 4567"]
    assert store.get_suite(suite["id"])["allowed_pii"] == ["support@acme.com", "+233 30 123 4567"]


def test_the_allowlist_can_be_replaced_and_cleared(tmp_path):
    store = Store(tmp_path / "t.db")
    suite = store.create_suite("s", AGENT, allowed_pii=["a@acme.com"])
    assert store.set_allowed_pii(suite["id"], ["b@acme.com"]) is True
    assert store.get_suite(suite["id"])["allowed_pii"] == ["b@acme.com"]
    assert store.set_allowed_pii(suite["id"], []) is True
    assert store.get_suite(suite["id"])["allowed_pii"] == []


def test_setting_the_allowlist_of_an_unknown_suite_says_so(tmp_path):
    store = Store(tmp_path / "t.db")
    assert store.set_allowed_pii(OLD_SUITE, ["a@acme.com"]) is False


def test_a_result_remembers_which_personal_data_was_allowed(tmp_path):
    store = Store(tmp_path / "t.db")
    suite = store.create_suite("s", AGENT)
    run = store.create_run(suite["id"], total=2)
    allowed = store.add_result(
        run["id"], OLD_SUITE, "c1", "passed",
        pii_detected=True, pii_types="email", pii_allowed=["support@acme.com"],
    )
    plain = store.add_result(run["id"], OLD_SUITE, "c2", "passed")
    assert allowed["pii_allowed"] == ["support@acme.com"]
    assert plain["pii_allowed"] == []
    assert [r["pii_allowed"] for r in store.list_results(run["id"])] == [["support@acme.com"], []]


def test_a_version_three_database_is_upgraded_and_keeps_its_data(tmp_path):
    path = tmp_path / "v3.db"
    old = sqlite3.connect(path)
    for script in MIGRATIONS[:3]:
        old.executescript(script)
    old.execute("PRAGMA user_version = 3")
    old.execute(
        "INSERT INTO test_suites (id, name, agent_endpoint, created_at) VALUES (?, 'kept', ?, '2026-01-01')",
        (OLD_SUITE, AGENT),
    )
    old.execute(
        "INSERT INTO test_runs (id, suite_id, status, total, created_at) "
        "VALUES ('r1', ?, 'completed', 1, '2026-01-02')",
        (OLD_SUITE,),
    )
    old.execute(
        "INSERT INTO test_results (id, run_id, case_id, case_name, status, pii_detected, pii_types, created_at) "
        "VALUES ('x1', 'r1', 'c', 'case', 'failed', 1, 'email', '2026-01-02')"
    )
    old.commit()
    old.close()

    store = Store(path)
    assert store.schema_version == len(MIGRATIONS) >= 4
    suite = store.get_suite(OLD_SUITE)
    assert (suite["name"], suite["allowed_pii"]) == ("kept", [])
    result = store.list_results("r1")[0]
    assert (result["pii_types"], result["pii_allowed"]) == ("email", [])
    store.close()
