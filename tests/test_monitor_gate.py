import httpx
from fastapi.testclient import TestClient

import main
from judge.errors import error_for_status

client = TestClient(main.app)

SUITE = {"id": "s1", "name": "demo", "webhook_url": None}
CASES = [
    {"name": f"c{i}", "input": "i", "expected_output": "4", "match_type": "semantic"}
    for i in range(6)
]


def fake_db():
    def handler(request):
        path = request.url.path
        if path.endswith("/test_suites"):
            return httpx.Response(200, json=[SUITE])
        if path.endswith("/test_cases"):
            return httpx.Response(200, json=CASES)
        if path.endswith("/monitoring_results"):
            return httpx.Response(200 if request.method == "GET" else 201, json=[])
        return httpx.Response(404, json=[])

    return lambda: httpx.Client(base_url="http://fake", transport=httpx.MockTransport(handler))


def test_monitor_asks_a_dead_judge_only_once_for_many_semantic_cases(monkeypatch):
    calls = []

    def dead_judge(prompt, api_key=None):
        calls.append(prompt)
        raise error_for_status(503, detail="overloaded")

    monkeypatch.setattr(main, "db", fake_db())
    monkeypatch.setattr(main, "ask_judge", dead_judge)
    response = client.post(
        "/monitor", json={"suite_id": "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10", "input": "q", "actual_output": "it is five"}
    )
    assert response.status_code == 200
    assert len(calls) == 1