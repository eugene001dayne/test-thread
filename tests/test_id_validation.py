import httpx
import pytest
from fastapi.testclient import TestClient

import main

client = TestClient(main.app)
GOOD = "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10"

BAD_IDS = [
    "abc%26select%3D%2A",
    "x%26suite_id%3Dneq.0",
    "1%20or%201%3D1",
    "not-a-uuid",
    GOOD + "%0A",
    GOOD[:-1],
    "%27%3B%20drop%20table",
]

ID_ROUTES = [
    ("GET", "/suites/{id}/cases"),
    ("GET", "/runs/{id}"),
    ("GET", "/trajectories/{id}"),
    ("GET", "/monitor/{id}/drift"),
    ("POST", "/suites/{id}/schedule"),
]


class RecordingDb:
    def __init__(self):
        self.requests = []

    def __call__(self):
        def handler(request):
            self.requests.append(str(request.url))
            return httpx.Response(200, json=[])

        return httpx.Client(base_url="http://fake", transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("bad", BAD_IDS)
@pytest.mark.parametrize("method, template", ID_ROUTES)
def test_bad_ids_in_the_path_never_reach_the_database(monkeypatch, method, template, bad):
    db = RecordingDb()
    monkeypatch.setattr(main, "db", db)
    kwargs = {"json": {"schedule": "daily", "schedule_enabled": True}} if method == "POST" else {}
    response = client.request(method, template.replace("{id}", bad), **kwargs)
    assert response.status_code in (404, 422)
    assert db.requests == []


def test_a_real_uuid_reaches_the_store_unchanged():
    suite = main.get_store().create_suite("demo", "http://8.8.8.8/chat")
    case = main.get_store().add_case(suite["id"], "c", "in", "out")
    response = client.get(f"/suites/{suite['id']}/cases")
    assert response.status_code == 200
    assert [c["id"] for c in response.json()] == [case["id"]]

def test_uppercase_uuids_are_accepted(monkeypatch):
    monkeypatch.setattr(main, "db", RecordingDb())
    assert client.get(f"/suites/{GOOD.upper()}/cases").status_code == 200


@pytest.mark.parametrize(
    "path, body",
    [
        ("/trigger", {"suite_id": "{bad}"}),
        ("/monitor", {"suite_id": "{bad}", "input": "q", "actual_output": "a"}),
        ("/trajectory", {"run_id": "{bad}", "case_id": GOOD, "steps": []}),
        ("/trajectory", {"run_id": GOOD, "case_id": "{bad}", "steps": []}),
    ],
)
def test_bad_ids_in_request_bodies_are_rejected(monkeypatch, path, body):
    db = RecordingDb()
    monkeypatch.setattr(main, "db", db)
    payload = {k: ("abc&select=*" if v == "{bad}" else v) for k, v in body.items()}
    response = client.post(path, json=payload)
    assert response.status_code == 422
    assert db.requests == []


def test_real_uuids_in_a_request_body_still_work(monkeypatch):
    db = RecordingDb()
    monkeypatch.setattr(main, "db", db)
    response = client.post("/trajectory", json={"run_id": GOOD, "case_id": GOOD, "steps": []})
    assert response.status_code == 200
    assert len(db.requests) == 1