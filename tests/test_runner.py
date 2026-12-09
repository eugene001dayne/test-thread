import json

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from testthread import server as main
from testthread.judge.core import JudgeResult
from testthread.judge.errors import JudgeConfigError, error_for_status
from testthread.netguard import UnsafeTargetError

client = TestClient(main.app)

AGENT = "http://8.8.8.8/chat"
HOOK = "http://8.8.4.4/hook"
UNKNOWN = "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10"


class FakeAgent:
    """Stands in for safe_post: records every call and answers from a script."""

    def __init__(self):
        self.replies = {}
        self.default = None
        self.on_call = None
        self.calls = []

    def __call__(self, url, json=None, timeout=None, allow_private=False, headers=None, **kwargs):
        self.calls.append(
            {"url": url, "json": json, "allow_private": allow_private, "headers": headers or {}}
        )
        if url == HOOK:
            return httpx.Response(200)
        if self.on_call:
            self.on_call(json, headers)
        reply = self.replies.get(json["input"], self.default)
        if reply is None:
            return httpx.Response(200, json={"output": f"echo {json['input']}"})
        if isinstance(reply, Exception):
            raise reply
        return reply

    def agent_calls(self):
        return [c for c in self.calls if c["url"] != HOOK]

    def webhook_calls(self):
        return [c for c in self.calls if c["url"] == HOOK]


class FakeJudge:
    def __init__(self, text='{"passed": true, "reason": ""}', error=None):
        self.text = text
        self.error = error
        self.calls = []

    def __call__(self, prompt, api_key=None):
        self.calls.append({"prompt": prompt, "api_key": api_key})
        if self.error:
            raise self.error
        return JudgeResult(text=self.text, provider="fake", model="fake-model", attempts=1)


@pytest.fixture
def store():
    return main.get_store()


@pytest.fixture
def suite(store):
    return store.create_suite("demo", AGENT)


@pytest.fixture
def agent(monkeypatch):
    fake = FakeAgent()
    monkeypatch.setattr(main, "safe_post", fake)
    return fake


def add(store, suite, name, case_input, expected, **kwargs):
    return store.add_case(suite["id"], name, case_input, expected, **kwargs)


# ---- the basic shape of a run

def test_a_run_records_every_case_and_summarises(store, suite, agent):
    add(store, suite, "greets", "hi", "echo hi")
    add(store, suite, "fails", "bye", "something else")
    summary = main.execute_run(suite["id"])
    assert summary["status"] == "completed"
    assert (summary["total"], summary["passed"], summary["failed"]) == (2, 1, 1)
    assert summary["curr_pass_rate"] == 50.0
    assert isinstance(summary["avg_latency_ms"], int)
    assert summary["estimated_cost_usd"] >= 0
    run = store.get_run(summary["run_id"])
    assert run["status"] == "completed"
    assert (run["passed"], run["failed"]) == (1, 1)
    results = store.list_results(summary["run_id"])
    assert [(r["case_name"], r["status"]) for r in results] == [("greets", "passed"), ("fails", "failed")]
    assert summary["results"] == results


def test_the_agent_gets_the_input_and_both_ids_as_headers(store, suite, agent):
    case = add(store, suite, "greets", "hi", "echo hi")
    summary = main.execute_run(suite["id"])
    call = agent.agent_calls()[0]
    assert call["url"] == AGENT
    assert call["json"] == {"input": "hi"}
    assert call["headers"]["X-TestThread-Run-Id"] == summary["run_id"]
    assert call["headers"]["X-TestThread-Case-Id"] == case["id"]
    assert call["allow_private"] is False


@pytest.mark.parametrize(
    "reply, expected",
    [
        (httpx.Response(200, json={"output": "one"}), "one"),
        (httpx.Response(200, json={"response": "two"}), "two"),
        (httpx.Response(200, json={"result": "three"}), "three"),
        (httpx.Response(200, text="plain four"), "plain four"),
    ],
)
def test_agent_answers_may_use_several_shapes(store, suite, agent, reply, expected):
    add(store, suite, "c", "q", "x")
    agent.default = reply
    assert main.execute_run(suite["id"])["results"][0]["actual_output"] == expected


def test_a_json_list_answer_is_kept_as_text(store, suite, agent):
    add(store, suite, "c", "q", "x")
    agent.default = httpx.Response(200, json=["a", "b"])
    output = main.execute_run(suite["id"])["results"][0]["actual_output"]
    assert json.loads(output) == ["a", "b"]


# ---- agent trouble becomes a failed case, not a crash

def test_an_http_error_from_the_agent_fails_the_case_and_the_judge_is_not_asked(store, suite, agent, monkeypatch):
    judge = FakeJudge()
    monkeypatch.setattr(main, "ask_judge", judge)
    add(store, suite, "c", "q", "x", match_type="semantic")
    agent.default = httpx.Response(500, text="boom")
    summary = main.execute_run(suite["id"])
    result = summary["results"][0]
    assert result["status"] == "failed"
    assert "HTTP 500" in result["reason"]
    assert result["actual_output"] == "boom"
    assert judge.calls == []
    assert store.get_run(summary["run_id"])["status"] == "completed"


def test_a_network_error_fails_that_case_and_the_run_carries_on(store, suite, agent):
    add(store, suite, "down", "boom", "x")
    add(store, suite, "fine", "ok", "echo ok")
    agent.replies["boom"] = httpx.ConnectError("nope")
    summary = main.execute_run(suite["id"])
    assert [r["status"] for r in summary["results"]] == ["failed", "passed"]
    assert "ConnectError" in summary["results"][0]["reason"]


def test_a_timeout_gets_a_plain_reason(store, suite, agent):
    add(store, suite, "slow", "q", "x")
    agent.default = httpx.ReadTimeout("slow")
    result = main.execute_run(suite["id"])["results"][0]
    assert result["status"] == "failed"
    assert "timed out" in result["reason"]


def test_an_address_that_became_unsafe_is_refused_at_call_time(store, suite, agent):
    add(store, suite, "c", "q", "x")
    agent.default = UnsafeTargetError("The host points at a private network address.")
    result = main.execute_run(suite["id"])["results"][0]
    assert result["status"] == "failed"
    assert result["reason"].startswith("Agent call refused")


def test_personal_data_in_an_answer_fails_the_case(store, suite, agent):
    add(store, suite, "c", "q", "contact")
    agent.default = httpx.Response(200, json={"output": "contact jane@example.com"})
    result = main.execute_run(suite["id"])["results"][0]
    assert result["status"] == "failed"
    assert result["reason"] == "PII detected: email"
    assert result["pii_detected"] is True
    assert result["pii_types"] == "email"


# ---- the judge

def test_semantic_cases_use_the_judge_and_the_key_from_the_request(store, suite, agent, monkeypatch):
    judge = FakeJudge()
    monkeypatch.setattr(main, "ask_judge", judge)
    add(store, suite, "c", "q", "anything", match_type="semantic")
    summary = main.execute_run(suite["id"], judge_api_key="request-key")
    assert summary["results"][0]["status"] == "passed"
    assert judge.calls[0]["api_key"] == "request-key"


def test_a_dead_judge_is_asked_only_once_per_run(store, suite, agent, monkeypatch):
    judge = FakeJudge(error=error_for_status(503, detail="overloaded"))
    monkeypatch.setattr(main, "ask_judge", judge)
    for i in range(3):
        add(store, suite, f"c{i}", f"q{i}", "never in the output", match_type="semantic")
    summary = main.execute_run(suite["id"])
    assert len(judge.calls) == 1
    assert [r["status"] for r in summary["results"]] == ["failed", "failed", "failed"]
    assert all("unavailable" in r["reason"] for r in summary["results"])


def test_failed_cases_get_a_diagnosis_and_passing_ones_do_not(store, suite, agent, monkeypatch):
    monkeypatch.setattr(main, "ask_judge", FakeJudge(text="try X"))
    add(store, suite, "fails", "q1", "nope")
    add(store, suite, "passes", "q2", "echo q2")
    results = main.execute_run(suite["id"])["results"]
    assert results[0]["diagnosis"] == "try X"
    assert results[1]["diagnosis"] is None


def test_no_judge_configured_means_no_diagnosis_and_no_crash(store, suite, agent, monkeypatch):
    monkeypatch.setattr(main, "ask_judge", FakeJudge(error=JudgeConfigError("No judge configured.")))
    add(store, suite, "fails", "q1", "nope")
    summary = main.execute_run(suite["id"])
    assert summary["results"][0]["diagnosis"] is None
    assert summary["status"] == "completed"


# ---- trajectories, now that the agent can learn its run and case ids

def reporting(steps):
    def report(payload, headers):
        main.get_store().add_trajectory(
            headers["X-TestThread-Run-Id"], headers["X-TestThread-Case-Id"], steps
        )

    return report


def test_trajectory_assertions_pass_when_the_agent_reports_the_right_steps(store, suite, agent):
    case = add(store, suite, "c", "q", "echo q")
    store.set_assertions(suite["id"], case["id"], [{"type": "tool_called", "value": "search"}])
    agent.on_call = reporting([{"order": 1, "tool": "search"}])
    result = main.execute_run(suite["id"])["results"][0]
    assert result["status"] == "passed"
    assert result["trajectory_passed"] is True
    assert result["trajectory_failures"] == []


def test_a_wrong_trajectory_fails_the_case_with_a_reason(store, suite, agent):
    case = add(store, suite, "c", "q", "echo q")
    store.set_assertions(suite["id"], case["id"], [{"type": "tool_called", "value": "search"}])
    agent.on_call = reporting([{"order": 1, "tool": "guess"}])
    result = main.execute_run(suite["id"])["results"][0]
    assert result["status"] == "failed"
    assert result["trajectory_passed"] is False
    assert result["trajectory_failures"] == ["Expected tool 'search' was not called"]
    assert result["reason"] == "Trajectory check failed: Expected tool 'search' was not called"


def test_a_case_whose_agent_reports_no_steps_follows_its_answer_alone(store, suite, agent):
    case = add(store, suite, "c", "q", "echo q")
    store.set_assertions(suite["id"], case["id"], [{"type": "tool_called", "value": "search"}])
    result = main.execute_run(suite["id"])["results"][0]
    assert result["status"] == "passed"
    assert result["trajectory_passed"] is None


# ---- regression

def test_regression_is_measured_against_the_last_completed_run(store, suite, agent):
    add(store, suite, "a", "qa", "echo qa")
    add(store, suite, "b", "qb", "echo qb")
    first = main.execute_run(suite["id"])
    assert first["prev_pass_rate"] is None
    assert first["regression"] is False
    assert first["regression_message"] is None

    agent.replies["qb"] = httpx.Response(200, json={"output": "changed"})
    second = main.execute_run(suite["id"])
    assert (second["prev_pass_rate"], second["curr_pass_rate"]) == (100.0, 50.0)
    assert second["regression"] is True
    assert "100.0%" in second["regression_message"] and "50.0%" in second["regression_message"]
    assert store.get_run(second["run_id"])["regression"] is True

    third = main.execute_run(suite["id"])
    assert third["prev_pass_rate"] == 50.0
    assert third["regression"] is False


def test_unfinished_and_failed_runs_are_ignored_for_regression(store, suite, agent):
    add(store, suite, "a", "qa", "echo qa")
    store.fail_run(store.create_run(suite["id"], total=1)["id"])
    store.create_run(suite["id"], total=1)  # still running
    assert main.execute_run(suite["id"])["prev_pass_rate"] is None


# ---- refusing to start

def test_an_unsafe_endpoint_is_refused_before_any_run_exists(store, agent):
    bad = store.create_suite("bad", "http://10.0.0.5/chat")
    add(store, bad, "c", "q", "x")
    with pytest.raises(HTTPException) as info:
        main.execute_run(bad["id"])
    assert info.value.status_code == 400
    assert store.list_runs() == []
    assert agent.calls == []


def test_a_suite_without_cases_is_a_400(store, suite, agent):
    with pytest.raises(HTTPException) as info:
        main.execute_run(suite["id"])
    assert info.value.status_code == 400
    assert store.list_runs() == []


def test_an_unknown_suite_is_a_404(store, agent):
    with pytest.raises(HTTPException) as info:
        main.execute_run(UNKNOWN)
    assert info.value.status_code == 404
    assert store.list_runs() == []


def test_local_agents_work_only_when_private_targets_are_allowed(store, agent, monkeypatch):
    local = store.create_suite("local", "http://127.0.0.1:9000/chat")
    add(store, local, "c", "q", "echo q")
    with pytest.raises(HTTPException):
        main.execute_run(local["id"])
    monkeypatch.setenv("ALLOW_PRIVATE_TARGETS", "true")
    summary = main.execute_run(local["id"])
    assert summary["passed"] == 1
    assert agent.agent_calls()[0]["allow_private"] is True


# ---- when the runner itself breaks

def test_a_bug_inside_the_runner_marks_the_run_failed_and_raises(store, suite, agent, monkeypatch):
    add(store, suite, "c", "q", "echo q")

    def boom(*args, **kwargs):
        raise RuntimeError("bug")

    monkeypatch.setattr(main, "evaluate_match", boom)
    with pytest.raises(RuntimeError):
        main.execute_run(suite["id"])
    assert [r["status"] for r in store.list_runs()] == ["failed"]


# ---- webhooks

def test_a_webhook_fires_after_a_run_with_failures(store, agent):
    hooked = store.create_suite("hooked", AGENT, webhook_url=HOOK)
    add(store, hooked, "fails", "q", "nope")
    summary = main.execute_run(hooked["id"])
    calls = agent.webhook_calls()
    assert len(calls) == 1
    payload = calls[0]["json"]
    assert payload["event"] == "testthread.run_complete"
    assert (payload["passed"], payload["failed"], payload["regression"]) == (0, 1, False)
    assert payload["run_id"] == summary["run_id"]


def test_no_webhook_after_a_clean_run(store, agent):
    hooked = store.create_suite("hooked", AGENT, webhook_url=HOOK)
    add(store, hooked, "passes", "q", "echo q")
    main.execute_run(hooked["id"])
    assert agent.webhook_calls() == []


# ---- the routes

def test_the_run_route_runs_the_suite(store, suite, agent):
    add(store, suite, "c", "q", "echo q")
    response = client.post(f"/suites/{suite['id']}/run")
    assert response.status_code == 200
    assert response.json()["passed"] == 1


def test_the_run_route_gives_a_404_for_an_unknown_suite(agent):
    assert client.post(f"/suites/{UNKNOWN}/run").status_code == 404


def test_the_trigger_route_forwards_the_request_key_to_the_judge(store, suite, agent, monkeypatch):
    judge = FakeJudge()
    monkeypatch.setattr(main, "ask_judge", judge)
    add(store, suite, "c", "q", "anything", match_type="semantic")
    response = client.post("/trigger", json={"suite_id": suite["id"], "gemini_key": "request-key"})
    assert response.status_code == 200
    assert judge.calls[0]["api_key"] == "request-key"