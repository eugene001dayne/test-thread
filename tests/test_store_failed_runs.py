import pytest

from testthread.store import NotFound, Store

UNKNOWN = "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10"


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "testthread.db")
    yield s
    s.close()


@pytest.fixture
def suite(store):
    return store.create_suite("demo", "http://8.8.8.8/chat")


def test_a_run_that_is_still_running_can_be_marked_failed(store, suite):
    run = store.create_run(suite["id"], total=3)
    failed = store.fail_run(run["id"])
    assert failed["status"] == "failed"
    assert failed["completed_at"] is not None
    assert store.get_run(run["id"]) == failed


def test_failing_an_unknown_run_is_an_error(store):
    with pytest.raises(NotFound):
        store.fail_run(UNKNOWN)


def test_a_finished_run_cannot_be_turned_into_a_failed_one(store, suite):
    run = store.create_run(suite["id"], total=1)
    done = store.complete_run(run["id"], passed=1, failed=0, curr_pass_rate=100.0)
    assert store.fail_run(run["id"]) == done
    assert store.get_run(run["id"])["status"] == "completed"


def test_a_failed_run_is_never_the_last_completed_run(store, suite):
    good = store.create_run(suite["id"], total=1)
    store.complete_run(good["id"], passed=1, failed=0, curr_pass_rate=100.0)
    bad = store.create_run(suite["id"], total=1)
    store.fail_run(bad["id"])
    assert store.last_completed_run(suite["id"])["id"] == good["id"]


def test_a_failed_run_is_counted_but_never_rated(store, suite):
    done = store.create_run(suite["id"], total=2)
    store.complete_run(done["id"], passed=1, failed=1)
    store.fail_run(store.create_run(suite["id"], total=5)["id"])
    stats = store.dashboard_stats()
    assert stats["total_runs"] == 2
    assert stats["overall_pass_rate"] == 50.0