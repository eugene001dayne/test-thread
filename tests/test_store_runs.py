import sqlite3
from datetime import datetime

import pytest

from testthread.store import MIGRATIONS, NotFound, Store

UNKNOWN = "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10"


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "testthread.db")
    yield s
    s.close()


@pytest.fixture
def suite(store):
    return store.create_suite("demo", "http://8.8.8.8/chat")


def test_a_new_run_starts_in_the_running_state(store, suite):
    run = store.create_run(suite["id"], total=3)
    assert run["suite_id"] == suite["id"]
    assert run["status"] == "running"
    assert run["total"] == 3
    assert run["passed"] == 0
    assert run["failed"] == 0
    assert run["regression"] is False
    assert run["completed_at"] is None
    datetime.fromisoformat(run["created_at"])


def test_a_run_needs_an_existing_suite(store):
    with pytest.raises(NotFound):
        store.create_run(UNKNOWN, total=1)


def test_get_run_returns_none_for_unknown_ids(store, suite):
    run = store.create_run(suite["id"], total=1)
    assert store.get_run(run["id"]) == run
    assert store.get_run(UNKNOWN) is None


def test_completing_a_run_records_the_totals_and_the_time(store, suite):
    run = store.create_run(suite["id"], total=4)
    done = store.complete_run(
        run["id"], passed=3, failed=1, avg_latency_ms=120, regression=True,
        prev_pass_rate=100.0, curr_pass_rate=75.0, estimated_cost_usd=0.0021,
    )
    assert done["status"] == "completed"
    assert (done["passed"], done["failed"]) == (3, 1)
    assert done["avg_latency_ms"] == 120
    assert done["regression"] is True
    assert done["prev_pass_rate"] == 100.0
    assert done["curr_pass_rate"] == 75.0
    assert done["estimated_cost_usd"] == 0.0021
    datetime.fromisoformat(done["completed_at"])
    assert store.get_run(run["id"]) == done


def test_completing_an_unknown_run_is_an_error(store):
    with pytest.raises(NotFound):
        store.complete_run(UNKNOWN, passed=0, failed=0)


def test_runs_are_listed_newest_first_across_suites_with_a_limit(store, suite):
    other = store.create_suite("other", "http://8.8.8.8/b")
    ids = [store.create_run(s["id"], total=1)["id"] for s in (suite, other, suite)]
    assert [r["id"] for r in store.list_runs()] == list(reversed(ids))
    assert [r["id"] for r in store.list_runs(limit=2)] == list(reversed(ids))[:2]


def test_the_last_completed_run_ignores_running_runs_and_other_suites(store, suite):
    other = store.create_suite("other", "http://8.8.8.8/b")
    assert store.last_completed_run(suite["id"]) is None
    first = store.create_run(suite["id"], total=1)
    store.complete_run(first["id"], passed=1, failed=0, curr_pass_rate=100.0)
    second = store.create_run(suite["id"], total=1)
    store.complete_run(second["id"], passed=0, failed=1, curr_pass_rate=0.0)
    store.create_run(suite["id"], total=1)  # still running, must be ignored
    elsewhere = store.create_run(other["id"], total=1)
    store.complete_run(elsewhere["id"], passed=1, failed=0, curr_pass_rate=100.0)
    assert store.last_completed_run(suite["id"])["id"] == second["id"]
    assert store.last_completed_run(other["id"])["id"] == elsewhere["id"]


def test_adding_a_result_returns_it_with_clean_types(store, suite):
    run = store.create_run(suite["id"], total=1)
    result = store.add_result(
        run["id"], UNKNOWN, "greet", "failed",
        actual_output="bye", reason="Expected 'hello' not found in output", diagnosis="try X",
        latency_ms=250, pii_detected=True, pii_types="email, phone",
        input_tokens=12, output_tokens=7, estimated_cost_usd=0.0004,
        trajectory_passed=False, trajectory_failures=["Tool 'search' was not called"],
    )
    assert result["run_id"] == run["id"]
    assert result["case_name"] == "greet"
    assert result["status"] == "failed"
    assert result["pii_detected"] is True
    assert result["pii_types"] == "email, phone"
    assert result["trajectory_passed"] is False
    assert result["trajectory_failures"] == ["Tool 'search' was not called"]
    assert result["latency_ms"] == 250
    assert result["estimated_cost_usd"] == 0.0004


def test_a_result_with_only_the_basics_gets_sensible_defaults(store, suite):
    run = store.create_run(suite["id"], total=1)
    result = store.add_result(run["id"], UNKNOWN, "greet", "passed")
    assert result["pii_detected"] is False
    assert result["trajectory_passed"] is None
    assert result["trajectory_failures"] is None
    assert result["diagnosis"] is None
    assert result["input_tokens"] == 0
    assert result["estimated_cost_usd"] == 0


def test_a_result_needs_an_existing_run(store):
    with pytest.raises(NotFound):
        store.add_result(UNKNOWN, UNKNOWN, "greet", "passed")


def test_results_are_listed_oldest_first_and_only_for_their_run(store, suite):
    one = store.create_run(suite["id"], total=3)
    two = store.create_run(suite["id"], total=1)
    for name in ("a", "b", "c"):
        store.add_result(one["id"], UNKNOWN, name, "passed")
    store.add_result(two["id"], UNKNOWN, "other", "passed")
    assert [r["case_name"] for r in store.list_results(one["id"])] == ["a", "b", "c"]
    assert [r["case_name"] for r in store.list_results(two["id"])] == ["other"]
    assert store.list_results(UNKNOWN) == []


def test_awkward_text_in_results_is_stored_literally(store, suite):
    run = store.create_run(suite["id"], total=1)
    nasty = "x'); DROP TABLE test_results; --"
    store.add_result(run["id"], UNKNOWN, nasty, "failed", actual_output=nasty, reason=nasty)
    result = store.list_results(run["id"])[0]
    assert (result["case_name"], result["actual_output"], result["reason"]) == (nasty, nasty, nasty)


def test_an_old_database_is_upgraded_in_place_and_keeps_its_data(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(MIGRATIONS[0])
    old.execute("PRAGMA user_version = 1")
    old.execute(
        "INSERT INTO test_suites (id, name, agent_endpoint, created_at) VALUES (?, ?, ?, ?)",
        (UNKNOWN, "from the old days", "http://8.8.8.8/chat", "2026-01-01T00:00:00+00:00"),
    )
    old.commit()
    old.close()

    store = Store(path)
    assert store.schema_version == len(MIGRATIONS) >= 2
    assert store.get_suite(UNKNOWN)["name"] == "from the old days"
    run = store.create_run(UNKNOWN, total=1)
    assert store.get_run(run["id"]) is not None
    store.close()