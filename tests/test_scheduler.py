from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from testthread import server as main

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def ago(**kwargs):
    return (NOW - timedelta(**kwargs)).isoformat()


# ---- schedule_due: a plain function, so every rule is easy to pin

@pytest.mark.parametrize("schedule", ["hourly", "daily", "weekly"])
def test_a_suite_that_never_ran_is_due(schedule):
    assert main.schedule_due(schedule, None, NOW) is True


@pytest.mark.parametrize(
    "schedule, last_run, due",
    [
        ("hourly", ago(minutes=59), False),
        ("hourly", ago(hours=1), True),
        ("daily", ago(hours=23), False),
        ("daily", ago(days=1), True),
        ("weekly", ago(days=6), False),
        ("weekly", ago(days=7), True),
    ],
)
def test_a_suite_is_due_once_its_period_has_passed(schedule, last_run, due):
    assert main.schedule_due(schedule, last_run, NOW) is due


def test_a_z_suffix_and_a_missing_timezone_are_both_read_as_utc():
    assert main.schedule_due("hourly", "2026-12-08T11:30:00Z", NOW) is False
    assert main.schedule_due("hourly", "2026-12-08T10:30:00", NOW) is True


def test_an_unreadable_last_run_counts_as_never_run():
    assert main.schedule_due("daily", "last tuesday", NOW) is True


@pytest.mark.parametrize("schedule", [None, "", "yearly"])
def test_an_unknown_schedule_is_never_due(schedule):
    assert main.schedule_due(schedule, None, NOW) is False


# ---- run_scheduled_suites: runs what is due, records it, survives failures

@pytest.fixture
def store():
    return main.get_store()


@pytest.fixture
def runs(monkeypatch):
    ran = []

    def fake_execute_run(suite_id, judge_api_key=None):
        ran.append(suite_id)
        return {"run_id": "r-" + suite_id}

    monkeypatch.setattr(main, "execute_run", fake_execute_run)
    return ran


def scheduled(store, name, schedule="daily", enabled=True, last_run=None):
    suite = store.create_suite(name, "http://8.8.8.8/chat")
    store.set_schedule(suite["id"], schedule, enabled)
    if last_run:
        store.mark_scheduled_run(suite["id"], last_run)
    return suite


def test_only_due_and_enabled_suites_are_run(store, runs):
    due = scheduled(store, "due")
    scheduled(store, "recent", last_run=ago(hours=2))
    scheduled(store, "off", enabled=False)
    main.run_scheduled_suites(now=NOW)
    assert runs == [due["id"]]


def test_a_run_is_recorded_so_it_is_not_repeated(store, runs):
    suite = scheduled(store, "due")
    main.run_scheduled_suites(now=NOW)
    assert store.get_suite(suite["id"])["last_scheduled_run"] == NOW.isoformat()
    main.run_scheduled_suites(now=NOW + timedelta(minutes=30))
    assert runs == [suite["id"]]


def test_one_broken_suite_does_not_stop_the_others(store, monkeypatch):
    broken = scheduled(store, "broken")
    fine = scheduled(store, "fine")
    ran = []

    def fake_execute_run(suite_id, judge_api_key=None):
        ran.append(suite_id)
        if suite_id == broken["id"]:
            raise HTTPException(status_code=400, detail="No test cases in this suite")
        return {"run_id": "r1"}

    monkeypatch.setattr(main, "execute_run", fake_execute_run)
    outcome = main.run_scheduled_suites(now=NOW)
    assert ran == [broken["id"], fine["id"]]
    assert outcome == {broken["id"]: None, fine["id"]: "r1"}
    # Both count as attempted, so a broken suite is retried next period, not every 30 minutes.
    assert store.get_suite(broken["id"])["last_scheduled_run"] == NOW.isoformat()


def test_the_scheduler_job_really_runs_a_due_suite_end_to_end(store, monkeypatch):
    import httpx

    suite = scheduled(store, "real")
    store.add_case(suite["id"], "c", "hi", "echo hi")
    monkeypatch.setattr(
        main, "safe_post",
        lambda url, json=None, **kw: httpx.Response(200, json={"output": "echo " + json["input"]}),
    )
    outcome = main.run_scheduled_suites(now=NOW)
    run = store.get_run(outcome[suite["id"]])
    assert (run["status"], run["passed"]) == ("completed", 1)
