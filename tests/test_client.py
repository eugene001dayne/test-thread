import json

import httpx
import pytest

import testthread

SUITE = "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10"
CASE = "11111111-2222-4333-8444-555555555555"
RUN = "99999999-8888-4777-8666-555555555555"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in ("TESTTHREAD_URL", "TESTTHREAD_API_KEY"):
        monkeypatch.delenv(name, raising=False)


class Recorder:
    """A fake server: remembers every request and answers with whatever it is told to."""

    def __init__(self, status=200, body=None):
        self.status, self.body, self.requests = status, {"ok": True} if body is None else body, []

    def __call__(self, request):
        self.requests.append(request)
        if isinstance(self.body, Exception):
            raise self.body
        if isinstance(self.body, str):
            return httpx.Response(self.status, text=self.body)
        return httpx.Response(self.status, json=self.body)

    @property
    def last(self):
        return self.requests[-1]

    def sent(self):
        return json.loads(self.last.content)


def connect(recorder, **kwargs):
    return testthread.TestThread(transport=httpx.MockTransport(recorder), **kwargs)


# ---- where it connects, and how it identifies itself

def test_it_talks_to_a_server_on_this_computer_by_default():
    assert testthread.TestThread().base_url == "http://127.0.0.1:8000"


def test_the_address_can_come_from_the_environment_and_an_argument_wins(monkeypatch):
    monkeypatch.setenv("TESTTHREAD_URL", "http://tt.internal:9000/")
    assert testthread.TestThread().base_url == "http://tt.internal:9000"
    assert testthread.TestThread("http://other:1").base_url == "http://other:1"


def test_the_api_key_is_sent_as_a_bearer_token():
    server = Recorder()
    connect(server, api_key="secret-key-1234567").health()
    assert server.last.headers["authorization"] == "Bearer secret-key-1234567"


def test_the_api_key_can_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("TESTTHREAD_API_KEY", "from-the-environment-1")
    server = Recorder()
    connect(server).health()
    assert server.last.headers["authorization"] == "Bearer from-the-environment-1"


def test_without_a_key_no_authorization_header_is_sent():
    server = Recorder()
    connect(server).health()
    assert "authorization" not in server.last.headers


def test_pytest_does_not_mistake_the_client_for_a_test_class():
    assert testthread.TestThread.__test__ is False


def test_it_can_be_used_as_a_context_manager():
    with connect(Recorder()) as tt:
        assert tt.health() == {"ok": True}


# ---- what each call sends

def test_create_suite_can_carry_an_allowlist():
    server = Recorder()
    connect(server).create_suite("s", "http://a/chat", allowed_pii=["support@acme.com"])
    assert (server.last.method, server.last.url.path) == ("POST", "/suites")
    assert server.sent()["allowed_pii"] == ["support@acme.com"]


def test_create_suite_without_an_allowlist_sends_none():
    server = Recorder()
    connect(server).create_suite("s", "http://a/chat")
    assert "allowed_pii" not in server.sent()


def test_the_allowlist_can_be_replaced():
    server = Recorder()
    connect(server).set_allowed_pii(SUITE, ["a@acme.com"])
    assert (server.last.method, server.last.url.path) == ("PUT", f"/suites/{SUITE}/allowed-pii")
    assert server.sent() == {"allowed_pii": ["a@acme.com"]}


def test_trajectory_assertions_are_sent_as_a_list():
    server = Recorder()
    assertions = [{"type": "tool_called", "value": "search"}]
    connect(server).set_assertions(SUITE, CASE, assertions)
    assert server.last.url.path == f"/suites/{SUITE}/cases/{CASE}/assertions"
    assert server.sent() == assertions


def test_an_agent_can_report_its_trajectory():
    server = Recorder()
    steps = [{"order": 1, "tool": "search"}]
    connect(server).submit_trajectory(RUN, CASE, steps, case_name="c")
    assert server.last.url.path == "/trajectory"
    assert server.sent() == {"run_id": RUN, "case_id": CASE, "steps": steps, "case_name": "c"}


def test_trajectories_of_a_run_can_be_read():
    server = Recorder(body=[])
    assert connect(server).get_trajectories(RUN) == []
    assert (server.last.method, server.last.url.path) == ("GET", f"/trajectories/{RUN}")


def test_a_csv_is_sent_as_plain_text():
    server = Recorder()
    connect(server).import_csv(SUITE, "name,input,expected_output\na,b,c\n")
    assert server.last.url.path == f"/suites/{SUITE}/import-csv"
    assert server.last.content == b"name,input,expected_output\na,b,c\n"
    assert server.last.headers["content-type"].startswith("text/csv")


def test_running_a_suite_forwards_the_judge_key():
    server = Recorder()
    connect(server, gemini_key="judge-key").run_suite(SUITE)
    assert server.last.url.path == f"/suites/{SUITE}/run"
    assert server.sent() == {"gemini_key": "judge-key"}


@pytest.mark.parametrize(
    "call, method, path",
    [
        (lambda tt: tt.list_suites(), "GET", "/suites"),
        (lambda tt: tt.list_cases(SUITE), "GET", f"/suites/{SUITE}/cases"),
        (lambda tt: tt.add_case(SUITE, "n", "i", "e"), "POST", f"/suites/{SUITE}/cases"),
        (lambda tt: tt.list_runs(), "GET", "/runs"),
        (lambda tt: tt.get_run(RUN), "GET", f"/runs/{RUN}"),
        (lambda tt: tt.stats(), "GET", "/dashboard/stats"),
        (lambda tt: tt.get_drift(SUITE), "GET", f"/monitor/{SUITE}/drift"),
        (lambda tt: tt.monitor(SUITE, "i", "o"), "POST", "/monitor"),
        (lambda tt: tt.set_schedule(SUITE, "daily"), "POST", f"/suites/{SUITE}/schedule"),
        (lambda tt: tt.get_schedule(SUITE), "GET", f"/suites/{SUITE}/schedule"),
        (lambda tt: tt.diagnose("i", "e", "a"), "POST", "/diagnose"),
        (lambda tt: tt.generate_adversarial(SUITE), "POST", f"/suites/{SUITE}/generate-adversarial"),
    ],
)
def test_each_call_reaches_the_right_route(call, method, path):
    server = Recorder()
    call(connect(server))
    assert (server.last.method, server.last.url.path) == (method, path)


# ---- when something goes wrong

def test_a_server_error_carries_the_servers_explanation():
    server = Recorder(status=400, body={"detail": "allowed_pii rejected: '123-45-6789' is not allowed"})
    with pytest.raises(testthread.TestThreadError) as info:
        connect(server).set_allowed_pii(SUITE, ["123-45-6789"])
    assert info.value.status_code == 400
    assert "123-45-6789" in info.value.detail
    assert "400" in str(info.value) and "allowed_pii rejected" in str(info.value)


def test_a_validation_error_list_is_readable():
    detail = [{"loc": ["body", "name"], "msg": "Field required", "type": "missing"}]
    with pytest.raises(testthread.TestThreadError) as info:
        connect(Recorder(status=422, body={"detail": detail})).create_suite("s", "http://a/chat")
    assert "Field required" in str(info.value)


def test_an_answer_that_is_not_json_still_gives_a_clear_error():
    with pytest.raises(testthread.TestThreadError) as info:
        connect(Recorder(status=502, body="Bad gateway")).health()
    assert info.value.status_code == 502
    assert "Bad gateway" in str(info.value)


def test_a_wrong_key_says_so():
    with pytest.raises(testthread.TestThreadError) as info:
        connect(Recorder(status=401, body={"detail": "Missing or invalid API key."})).health()
    assert info.value.status_code == 401
    assert "api key" in str(info.value).lower()


def test_an_unreachable_server_says_how_to_start_it():
    server = Recorder(body=httpx.ConnectError("refused"))
    with pytest.raises(testthread.TestThreadError) as info:
        connect(server).health()
    assert info.value.status_code is None
    assert "127.0.0.1:8000" in str(info.value)
    assert "testthread serve" in str(info.value)
