from fastapi.testclient import TestClient

from testthread import server as main

client = TestClient(main.app)
BODY = {"name": "demo", "agent_endpoint": "http://8.8.8.8/chat"}


def test_the_database_lives_where_the_setting_says(tmp_path, monkeypatch):
    path = tmp_path / "elsewhere" / "mine.db"
    monkeypatch.setenv("TESTTHREAD_DB", str(path))
    monkeypatch.setattr(main, "_store", None)
    main.get_store().create_suite("x", "http://8.8.8.8/a")
    assert path.exists()


def test_the_store_is_opened_once_and_shared():
    assert main.get_store() is main.get_store()


def test_creating_a_suite_saves_it_and_returns_it():
    response = client.post(
        "/suites", json={**BODY, "description": "d", "webhook_url": "http://8.8.4.4/hook"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "demo"
    assert data["description"] == "d"
    assert data["webhook_url"] == "http://8.8.4.4/hook"
    assert main.get_store().get_suite(data["id"]) == data


def test_listing_suites_returns_newest_first():
    for name in ("a", "b", "c"):
        client.post("/suites", json={**BODY, "name": name})
    assert [s["name"] for s in client.get("/suites").json()] == ["c", "b", "a"]


def test_a_fresh_server_lists_no_suites():
    assert client.get("/suites").json() == []


def test_an_unsafe_endpoint_saves_nothing():
    response = client.post("/suites", json={**BODY, "agent_endpoint": "http://10.0.0.5/chat"})
    assert response.status_code == 400
    assert main.get_store().list_suites() == []