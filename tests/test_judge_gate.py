import pytest

from testthread import server as main
from testthread.judge.core import JudgeResult
from testthread.judge.errors import JudgeConfigError, JudgeServerError, error_for_status
from testthread.judge.gate import JudgeGate


def result(text="ok"):
    return JudgeResult(text=text, provider="fake", model="fake-model", attempts=1)


class Recorder:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, prompt, api_key=None):
        self.calls.append((prompt, api_key))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def test_passes_prompt_and_key_through_and_returns_the_result():
    ask = Recorder([result("hello")])
    gate = JudgeGate(ask)
    assert gate("p", api_key="k").text == "hello"
    assert ask.calls == [("p", "k")]


def test_success_does_not_turn_it_off():
    ask = Recorder([result(), result()])
    gate = JudgeGate(ask)
    gate("a")
    gate("b")
    assert len(ask.calls) == 2


def test_first_failure_is_raised_and_later_calls_fail_fast_without_asking():
    ask = Recorder([error_for_status(503, detail="overloaded")])
    gate = JudgeGate(ask)
    with pytest.raises(JudgeServerError) as first:
        gate("a")
    with pytest.raises(JudgeServerError) as second:
        gate("b")
    assert len(ask.calls) == 1
    assert second.value is first.value


def test_a_missing_setup_also_turns_it_off():
    ask = Recorder([JudgeConfigError("No judge configured.")])
    gate = JudgeGate(ask)
    for _ in range(3):
        with pytest.raises(JudgeConfigError):
            gate("a")
    assert len(ask.calls) == 1


def test_programming_errors_are_not_swallowed_and_do_not_turn_it_off():
    ask = Recorder([KeyError("bug"), result()])
    gate = JudgeGate(ask)
    with pytest.raises(KeyError):
        gate("a")
    assert gate("b").text == "ok"


def test_many_semantic_checks_ask_a_dead_judge_only_once():
    ask = Recorder([error_for_status(503, detail="overloaded")])
    gate = JudgeGate(ask)
    results = [main.evaluate_match("it is five", "4", "semantic", judge=gate) for _ in range(5)]
    assert len(ask.calls) == 1
    assert all(r["method"] == "contains_fallback" for r in results)
    assert all("unavailable" in r["reason"] for r in results)