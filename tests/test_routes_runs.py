import pytest
from fastapi.testclient import TestClient

from testthread import server as main

client = TestClient(main.app)

AGENT = "http://8.8.8.8/chat"
UNKNOWN = "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10"


@pytest.fixture
def store():
    return main.get_store()


@pytest.fixture
def suite(store):
    return store.create_suite("demo", AGENT)


def finished_run(store, suite, passed, failed):
    run = store.create_run(suite["id"], total=passed + failed)
    for i in range(passed + failed):
        status = "passed" if i < passed else "failed"
        store.add_result(run["id"], UNKNOWN, f"case {i}", status)
    return store.complete_run(run["id"], passed, failed)


# ---- runs

def test_runs_lists_the_newest_first(store, suite):
    first = finished_run(store, suite, 1, 0)
    second = finished_run(store, suite, 0, 1)
    response = client.get("/runs")
    assert response.status_code == 200
    assert [r["id"] for r in response.json()] == [second["id"], first["id"]]


def test_runs_is_empty_on_a_fresh_server():
    assert client.get("/runs").json() == []


def test_one_run_comes_with_its_results(store, suite):
    run = finished_run(store, suite, 1, 1)
    response = client.get(f"/runs/{run['id']}")
    assert response.status_code == 200
    data = response.json()
    assert (data["id"], data["status"], data["passed"], data["failed"]) == (run["id"], "completed", 1, 1)
    assert [r["status"] for r in data["results"]] == ["passed", "failed"]


def test_an_uppercase_run_id_finds_the_run(store, suite):
    run = finished_run(store, suite, 1, 0)
    assert client.get(f"/runs/{run['id'].upper()}").status_code == 200


def test_an_unknown_run_is_a_404():
    assert client.get(f"/runs/{UNKNOWN}").status_code == 404


# ---- dashboard

def test_the_dashboard_counts_what_is_in_the_store(store, suite):
    store.add_case(suite["id"], "c", "in", "out")
    finished_run(store, suite, 3, 1)
    store.fail_run(store.create_run(suite["id"], total=1)["id"])
    response = client.get("/dashboard/stats")
    assert response.status_code == 200
    assert response.json() == {
        "total_suites": 1, "total_cases": 1, "total_runs": 2, "overall_pass_rate": 75.0,
    }


def test_the_dashboard_on_a_fresh_server_is_all_zero():
    assert client.get("/dashboard/stats").json() == {
        "total_suites": 0, "total_cases": 0, "total_runs": 0, "overall_pass_rate": 0,
    }


# ---- trajectories

def test_a_submitted_trajectory_is_stored_and_listed(store):
    run_id, case_id = UNKNOWN, "11111111-2222-4333-8444-555555555555"
    steps = [{"order": 1, "tool": "search"}, {"order": 2, "tool": "answer", "args": {"q": 1}}]
    response = client.post(
        "/trajectory", json={"run_id": run_id, "case_id": case_id, "steps": steps, "case_name": "c"}
    )
    assert response.status_code == 200
    assert response.json()["steps"] == 2
    stored = store.get_trajectory(run_id, case_id)
    assert stored["id"] == response.json()["trajectory_id"]
    assert stored["steps"] == steps
    listed = client.get(f"/trajectories/{run_id}").json()
    assert [t["id"] for t in listed] == [stored["id"]]


def test_trajectory_ids_are_stored_in_lowercase(store):
    run_id, case_id = UNKNOWN, "11111111-2222-4333-8444-555555555555"
    client.post("/trajectory", json={"run_id": run_id.upper(), "case_id": case_id.upper(), "steps": []})
    assert store.get_trajectory(run_id, case_id) is not None


@pytest.mark.parametrize(
    "steps",
    [
        ["search"],
        [{"order": "first", "tool": "search"}],
        [{"tool": 5}],
    ],
)
def test_steps_the_runner_cannot_read_are_refused(store, steps):
    response = client.post("/trajectory", json={"run_id": UNKNOWN, "case_id": UNKNOWN, "steps": steps})
    assert response.status_code == 422
    assert store.list_trajectories(UNKNOWN) == []


def test_trajectories_of_an_unknown_run_is_an_empty_list():
    assert client.get(f"/trajectories/{UNKNOWN}").json() == []


# ---- schedule

def test_a_schedule_can_be_set_and_read_back(store, suite):
    response = client.post(
        f"/suites/{suite['id']}/schedule", json={"schedule": "daily", "schedule_enabled": True}
    )
    assert response.status_code == 200
    assert response.json() == {"suite_id": suite["id"], "schedule": "daily", "schedule_enabled": True}
    assert client.get(f"/suites/{suite['id']}/schedule").json() == {
        "schedule": "daily", "schedule_enabled": True, "last_scheduled_run": None,
    }
    assert [s["id"] for s in store.list_scheduled_suites()] == [suite["id"]]


def test_an_unknown_schedule_word_is_a_400(store, suite):
    response = client.post(
        f"/suites/{suite['id']}/schedule", json={"schedule": "yearly", "schedule_enabled": True}
    )
    assert response.status_code == 400
    assert store.list_scheduled_suites() == []


def test_scheduling_an_unknown_suite_is_a_404():
    response = client.post(f"/suites/{UNKNOWN}/schedule", json={"schedule": "daily", "schedule_enabled": True})
    assert response.status_code == 404


def test_reading_the_schedule_of_an_unknown_suite_is_a_404():
    assert client.get(f"/suites/{UNKNOWN}/schedule").status_code == 404
