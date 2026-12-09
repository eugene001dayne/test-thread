import pytest
from fastapi.testclient import TestClient

from testthread import server as main
from testthread.judge.errors import error_for_status

client = TestClient(main.app)

AGENT = "http://8.8.8.8/chat"
HOOK = "http://8.8.4.4/hook"
UNKNOWN = "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10"


@pytest.fixture
def store():
    return main.get_store()


@pytest.fixture
def hooks(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "fire_webhook", lambda url, payload: sent.append((url, payload)))
    return sent


def make_suite(store, expected=("four",), webhook_url=None, match_type="contains"):
    suite = store.create_suite("demo", AGENT, webhook_url=webhook_url)
    for i, text in enumerate(expected):
        store.add_case(suite["id"], f"c{i}", "q", text, match_type=match_type)
    return suite


def submit(suite_id, output):
    return client.post("/monitor", json={"suite_id": suite_id, "input": "q", "actual_output": output})


# ---- one submission

def test_a_good_answer_passes_and_is_saved(store, hooks):
    suite = make_suite(store)
    response = submit(suite["id"], "it is four")
    assert response.status_code == 200
    data = response.json()
    assert (data["passed"], data["drift_detected"], data["violations_count"]) == (True, False, 0)
    saved = store.list_monitoring_results(suite["id"])
    assert [s["id"] for s in saved] == [data["result_id"]]
    assert saved[0]["passed"] is True


def test_a_bad_answer_fails_with_the_reasons(store, hooks):
    suite = make_suite(store, expected=("four", "4"))
    data = submit(suite["id"], "it is five").json()
    assert data["passed"] is False
    assert data["reason"].startswith("2/2 cases violated.")
    assert [v["case_name"] for v in data["violations"]] == ["c0", "c1"]


def test_an_uppercase_suite_id_is_saved_in_lowercase(store, hooks):
    suite = make_suite(store)
    assert submit(suite["id"].upper(), "four").status_code == 200
    assert len(store.list_monitoring_results(suite["id"])) == 1


def test_an_unknown_suite_is_a_404(store, hooks):
    assert submit(UNKNOWN, "four").status_code == 404


def test_a_suite_without_cases_is_a_400_and_nothing_is_saved(store, hooks):
    suite = store.create_suite("empty", AGENT)
    assert submit(suite["id"], "four").status_code == 400
    assert store.list_monitoring_results(suite["id"]) == []


def test_a_dead_judge_is_asked_only_once_for_many_semantic_cases(store, hooks, monkeypatch):
    calls = []

    def dead_judge(prompt, api_key=None):
        calls.append(prompt)
        raise error_for_status(503, detail="overloaded")

    monkeypatch.setattr(main, "ask_judge", dead_judge)
    suite = make_suite(store, expected=("4",) * 6, match_type="semantic")
    assert submit(suite["id"], "it is five").status_code == 200
    assert len(calls) == 1


# ---- drift over the rolling window

def test_drift_is_not_judged_before_five_samples(store, hooks):
    suite = make_suite(store)
    results = [submit(suite["id"], "wrong").json() for _ in range(4)]
    assert [r["drift_detected"] for r in results] == [False] * 4


def test_the_fifth_bad_sample_itself_raises_drift_and_fires_the_webhook(store, hooks):
    suite = make_suite(store, webhook_url=HOOK)
    results = [submit(suite["id"], "wrong").json() for _ in range(5)]
    assert [r["drift_detected"] for r in results] == [False] * 4 + [True]
    assert len(hooks) == 1
    url, payload = hooks[0]
    assert url == HOOK
    assert payload["event"] == "testthread.drift_detected"
    assert payload["suite_id"] == suite["id"]


def test_mostly_good_samples_are_not_drift(store, hooks):
    suite = make_suite(store, webhook_url=HOOK)
    for output in ["four", "four", "four", "four", "wrong"]:
        last = submit(suite["id"], output).json()
    assert last["drift_detected"] is False
    assert hooks == []


# ---- the drift report

def test_the_drift_report_summarises_recent_samples(store, hooks):
    suite = make_suite(store)
    for output in ["four"] * 2 + ["wrong"] * 4:
        submit(suite["id"], output)
    response = client.get(f"/monitor/{suite['id']}/drift")
    assert response.status_code == 200
    data = response.json()
    assert data["suite_name"] == "demo"
    assert data["total_submissions"] == 6
    assert data["overall_pass_rate"] == 33.33
    assert data["rolling_pass_rate"] == 33.33
    assert data["drift_alert_active"] is True
    assert data["total_drift_events"] == 2
    assert len(data["recent_drift_events"]) == 2


def test_the_drift_report_of_an_unknown_suite_is_a_404():
    assert client.get(f"/monitor/{UNKNOWN}/drift").status_code == 404


def test_the_drift_report_of_a_quiet_suite_is_all_zero(store):
    suite = make_suite(store)
    data = client.get(f"/monitor/{suite['id']}/drift").json()
    assert (data["total_submissions"], data["drift_alert_active"], data["total_drift_events"]) == (0, False, 0)
