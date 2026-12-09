import sqlite3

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


# ---- scheduling

def test_setting_a_schedule_is_visible_on_the_suite(store, suite):
    assert store.set_schedule(suite["id"], "daily", True) is True
    got = store.get_suite(suite["id"])
    assert got["schedule"] == "daily"
    assert got["schedule_enabled"] is True


def test_setting_a_schedule_for_an_unknown_suite_changes_nothing(store):
    assert store.set_schedule(UNKNOWN, "daily", True) is False


def test_only_enabled_suites_are_listed_for_the_scheduler(store, suite):
    other = store.create_suite("other", "http://8.8.8.8/b")
    store.create_suite("never scheduled", "http://8.8.8.8/c")
    store.set_schedule(suite["id"], "hourly", True)
    store.set_schedule(other["id"], "weekly", True)
    assert [s["name"] for s in store.list_scheduled_suites()] == ["demo", "other"]
    store.set_schedule(other["id"], "weekly", False)
    assert [s["name"] for s in store.list_scheduled_suites()] == ["demo"]


def test_the_last_scheduled_run_time_is_recorded(store, suite):
    stamp = "2026-11-30T10:00:00+00:00"
    assert store.mark_scheduled_run(suite["id"], stamp) is True
    assert store.get_suite(suite["id"])["last_scheduled_run"] == stamp
    assert store.mark_scheduled_run(UNKNOWN, stamp) is False


# ---- trajectories

STEPS = [{"order": 1, "tool": "search", "action": "query"}, {"order": 2, "tool": "answer"}]


def test_a_trajectory_is_stored_and_its_steps_come_back_as_data(store):
    saved = store.add_trajectory("run-1", "case-1", STEPS, case_name="greet")
    assert saved["steps"] == STEPS
    assert saved["case_name"] == "greet"
    assert store.get_trajectory("run-1", "case-1") == saved


def test_a_trajectory_does_not_need_the_run_to_exist_yet(store):
    assert store.add_trajectory(UNKNOWN, UNKNOWN, [])["steps"] == []


def test_the_newest_trajectory_wins_and_unknown_pairs_give_none(store):
    store.add_trajectory("run-1", "case-1", [{"tool": "old"}])
    newest = store.add_trajectory("run-1", "case-1", [{"tool": "new"}])
    assert store.get_trajectory("run-1", "case-1") == newest
    assert store.get_trajectory("run-1", "other-case") is None
    assert store.get_trajectory("other-run", "case-1") is None


def test_trajectories_are_listed_oldest_first_and_only_for_their_run(store):
    for case in ("a", "b", "c"):
        store.add_trajectory("run-1", case, [])
    store.add_trajectory("run-2", "z", [])
    assert [t["case_id"] for t in store.list_trajectories("run-1")] == ["a", "b", "c"]
    assert [t["case_id"] for t in store.list_trajectories("run-2")] == ["z"]
    assert store.list_trajectories("nope") == []


# ---- monitoring

def test_a_monitoring_result_needs_an_existing_suite(store):
    with pytest.raises(NotFound):
        store.add_monitoring_result(UNKNOWN, "q", "a", passed=True)


def test_a_monitoring_result_comes_back_with_clean_types(store, suite):
    saved = store.add_monitoring_result(
        suite["id"], "question", "answer", passed=False, reason="2/3 cases violated", drift_detected=True
    )
    assert saved["suite_id"] == suite["id"]
    assert saved["passed"] is False
    assert saved["drift_detected"] is True
    assert saved["reason"] == "2/3 cases violated"
    plain = store.add_monitoring_result(suite["id"], "q", "a", passed=True)
    assert plain["reason"] is None
    assert plain["drift_detected"] is False


def test_monitoring_results_are_newest_first_scoped_limited_and_filterable(store, suite):
    other = store.create_suite("other", "http://8.8.8.8/b")
    for i in range(5):
        store.add_monitoring_result(suite["id"], f"q{i}", "a", passed=True, drift_detected=(i == 3))
    store.add_monitoring_result(other["id"], "elsewhere", "a", passed=True)
    assert [r["input"] for r in store.list_monitoring_results(suite["id"])] == ["q4", "q3", "q2", "q1", "q0"]
    assert [r["input"] for r in store.list_monitoring_results(suite["id"], limit=2)] == ["q4", "q3"]
    assert [r["input"] for r in store.list_monitoring_results(suite["id"], drift_only=True)] == ["q3"]
    assert [r["input"] for r in store.list_monitoring_results(other["id"])] == ["elsewhere"]


def test_awkward_text_in_monitoring_is_stored_literally(store, suite):
    nasty = "x'); DROP TABLE monitoring_results; --"
    store.add_monitoring_result(suite["id"], nasty, nasty, passed=True, reason=nasty)
    saved = store.list_monitoring_results(suite["id"])[0]
    assert (saved["input"], saved["actual_output"], saved["reason"]) == (nasty, nasty, nasty)


# ---- dashboard

def test_an_empty_store_reports_zeros(store):
    assert store.dashboard_stats() == {
        "total_suites": 0, "total_cases": 0, "total_runs": 0, "overall_pass_rate": 0,
    }


def test_dashboard_counts_everything_but_rates_only_completed_runs(store, suite):
    other = store.create_suite("other", "http://8.8.8.8/b")
    store.add_case(suite["id"], "a", "in", "out")
    store.add_case(other["id"], "b", "in", "out")
    store.add_case(other["id"], "c", "in", "out")
    first = store.create_run(suite["id"], total=2)
    store.complete_run(first["id"], passed=2, failed=0)
    second = store.create_run(other["id"], total=1)
    store.complete_run(second["id"], passed=0, failed=1)
    store.create_run(suite["id"], total=5)  # still running: counted, but not rated
    assert store.dashboard_stats() == {
        "total_suites": 2, "total_cases": 3, "total_runs": 3, "overall_pass_rate": 66.67,
    }


# ---- upgrade

def test_a_version_two_database_is_upgraded_and_keeps_its_data(tmp_path):
    path = tmp_path / "v2.db"
    old = sqlite3.connect(path)
    old.execute("PRAGMA foreign_keys = ON")
    for script in MIGRATIONS[:2]:
        old.executescript(script)
    old.execute("PRAGMA user_version = 2")
    old.execute(
        "INSERT INTO test_suites (id, name, agent_endpoint, created_at) VALUES (?, ?, ?, ?)",
        (UNKNOWN, "kept", "http://8.8.8.8/chat", "2026-01-01T00:00:00+00:00"),
    )
    old.execute(
        "INSERT INTO test_runs (id, suite_id, status, total, passed, failed, created_at) "
        "VALUES ('r1', ?, 'completed', 2, 2, 0, '2026-01-02T00:00:00+00:00')",
        (UNKNOWN,),
    )
    old.commit()
    old.close()

    store = Store(path)
    assert store.schema_version == len(MIGRATIONS) >= 3
    assert store.get_suite(UNKNOWN)["name"] == "kept"
    assert store.get_run("r1")["passed"] == 2
    assert store.add_monitoring_result(UNKNOWN, "q", "a", passed=True)["passed"] is True
    assert store.add_trajectory("r1", "c", [])["steps"] == []
    store.close()