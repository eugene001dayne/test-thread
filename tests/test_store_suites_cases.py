import re
import threading
from datetime import datetime

import pytest

from testthread.store import NotFound, Store

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "testthread.db")
    yield s
    s.close()


def test_creating_a_suite_returns_it_with_an_id_and_a_timestamp(store):
    suite = store.create_suite("demo", "http://8.8.8.8/chat", description="d", webhook_url="http://8.8.4.4/h")
    assert UUID_RE.fullmatch(suite["id"])
    datetime.fromisoformat(suite["created_at"])
    assert suite["name"] == "demo"
    assert suite["agent_endpoint"] == "http://8.8.8.8/chat"
    assert suite["description"] == "d"
    assert suite["webhook_url"] == "http://8.8.4.4/h"
    assert suite["schedule"] is None
    assert suite["schedule_enabled"] is False


def test_optional_suite_fields_default_to_none(store):
    suite = store.create_suite("demo", "http://8.8.8.8/chat")
    assert suite["description"] is None
    assert suite["webhook_url"] is None


def test_get_suite_returns_the_same_data_and_none_for_unknown_ids(store):
    suite = store.create_suite("demo", "http://8.8.8.8/chat")
    assert store.get_suite(suite["id"]) == suite
    assert store.get_suite("3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10") is None


def test_suites_are_listed_newest_first_even_when_created_in_the_same_instant(store):
    names = ["first", "second", "third"]
    for name in names:
        store.create_suite(name, "http://8.8.8.8/chat")
    assert [s["name"] for s in store.list_suites()] == ["third", "second", "first"]


def test_data_survives_closing_and_reopening_the_file(tmp_path):
    path = tmp_path / "keep.db"
    first = Store(path)
    suite = first.create_suite("keep me", "http://8.8.8.8/chat")
    first.add_case(suite["id"], "c", "in", "out")
    first.close()
    second = Store(path)
    assert [s["name"] for s in second.list_suites()] == ["keep me"]
    assert len(second.list_cases(suite["id"])) == 1
    second.close()


def test_missing_folders_are_created(tmp_path):
    store = Store(tmp_path / "a" / "b" / "testthread.db")
    assert store.list_suites() == []
    store.close()


def test_schema_version_is_set_and_reopening_does_not_change_it(tmp_path):
    path = tmp_path / "v.db"
    first = Store(path)
    version = first.schema_version
    first.close()
    assert version >= 1
    second = Store(path)
    assert second.schema_version == version
    second.close()


def test_adding_a_case_returns_it_with_defaults(store):
    suite = store.create_suite("demo", "http://8.8.8.8/chat")
    case = store.add_case(suite["id"], "greet", "hi", "hello")
    assert UUID_RE.fullmatch(case["id"])
    assert case["suite_id"] == suite["id"]
    assert case["match_type"] == "contains"
    assert case["source"] == "manual"
    assert case["description"] is None
    assert case["trajectory_assertions"] is None


def test_a_case_needs_an_existing_suite(store):
    with pytest.raises(NotFound):
        store.add_case("3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10", "c", "in", "out")


def test_cases_are_listed_oldest_first_and_only_for_their_own_suite(store):
    one = store.create_suite("one", "http://8.8.8.8/a")
    two = store.create_suite("two", "http://8.8.8.8/b")
    for name in ("a", "b", "c"):
        store.add_case(one["id"], name, "in", "out")
    store.add_case(two["id"], "other", "in", "out")
    assert [c["name"] for c in store.list_cases(one["id"])] == ["a", "b", "c"]
    assert [c["name"] for c in store.list_cases(two["id"])] == ["other"]
    assert store.list_cases("3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10") == []


def test_assertions_are_stored_and_read_back_as_data(store):
    suite = store.create_suite("demo", "http://8.8.8.8/chat")
    case = store.add_case(suite["id"], "c", "in", "out")
    assertions = [{"type": "tool_called", "value": "search"}, {"type": "max_steps", "value": 3}]
    assert store.set_assertions(suite["id"], case["id"], assertions) is True
    assert store.list_cases(suite["id"])[0]["trajectory_assertions"] == assertions


def test_assertions_for_an_unknown_case_or_the_wrong_suite_change_nothing(store):
    one = store.create_suite("one", "http://8.8.8.8/a")
    two = store.create_suite("two", "http://8.8.8.8/b")
    case = store.add_case(one["id"], "c", "in", "out")
    assert store.set_assertions(one["id"], "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10", []) is False
    assert store.set_assertions(two["id"], case["id"], [{"type": "x"}]) is False
    assert store.list_cases(one["id"])[0]["trajectory_assertions"] is None


def test_awkward_text_is_stored_literally_and_never_run_as_sql(store):
    nasty = "x'); DROP TABLE test_cases; --"
    suite = store.create_suite(nasty, "http://8.8.8.8/chat", description="100% \" ; ' \\")
    case = store.add_case(suite["id"], nasty, nasty, "é ü 日本語 \n\t")
    assert store.get_suite(suite["id"])["name"] == nasty
    assert store.get_suite(suite["id"])["description"] == "100% \" ; ' \\"
    assert store.list_cases(suite["id"])[0] == case
    assert case["expected_output"] == "é ü 日本語 \n\t"


def test_many_threads_can_write_at_once(store):
    errors = []

    def worker(n):
        try:
            for i in range(10):
                store.create_suite(f"s{n}-{i}", "http://8.8.8.8/chat")
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(store.list_suites()) == 80