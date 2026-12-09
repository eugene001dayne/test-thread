import httpx

from testthread.outbound import safe_post


def test_extra_headers_reach_the_agent():
    seen = {}

    def handler(request):
        seen.update(dict(request.headers))
        return httpx.Response(200)

    safe_post(
        "http://8.8.8.8/chat",
        json={"input": "hi"},
        timeout=5,
        headers={"X-TestThread-Run-Id": "run-1", "X-TestThread-Case-Id": "case-1"},
        transport=httpx.MockTransport(handler),
    )
    assert seen["x-testthread-run-id"] == "run-1"
    assert seen["x-testthread-case-id"] == "case-1"


def test_no_extra_headers_is_still_fine():
    response = safe_post(
        "http://8.8.8.8/chat", json={}, timeout=5,
        transport=httpx.MockTransport(lambda request: httpx.Response(200)),
    )
    assert response.status_code == 200