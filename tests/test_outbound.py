import httpx
import pytest

from testthread.netguard import UnsafeTargetError
from testthread.outbound import private_targets_allowed, safe_post


def recording_transport(responses):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return responses.pop(0)

    return httpx.MockTransport(handler), seen


def test_posts_json_to_a_public_address():
    transport, seen = recording_transport([httpx.Response(200, json={"ok": True})])
    response = safe_post("http://8.8.8.8/hook", json={"a": 1}, timeout=5, transport=transport)
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert seen == ["http://8.8.8.8/hook"]


def test_blocked_addresses_never_reach_the_network():
    transport, seen = recording_transport([httpx.Response(200)])
    with pytest.raises(UnsafeTargetError):
        safe_post("http://10.0.0.5/hook", json={}, timeout=5, transport=transport)
    assert seen == []


def test_private_addresses_are_allowed_only_when_asked():
    transport, seen = recording_transport([httpx.Response(200)])
    safe_post("http://127.0.0.1:8000/chat", json={}, timeout=5, allow_private=True, transport=transport)
    assert seen == ["http://127.0.0.1:8000/chat"]


def test_redirects_are_not_followed():
    transport, seen = recording_transport(
        [httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})]
    )
    response = safe_post("http://8.8.8.8/start", json={}, timeout=5, transport=transport)
    assert response.status_code == 302
    assert seen == ["http://8.8.8.8/start"]


@pytest.mark.parametrize("value", ["1", "true", "TRUE", " yes ", "on"])
def test_private_targets_setting_accepts_truthy_words(value):
    assert private_targets_allowed({"ALLOW_PRIVATE_TARGETS": value}) is True


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off", "maybe", None])
def test_private_targets_setting_defaults_to_off(value):
    env = {} if value is None else {"ALLOW_PRIVATE_TARGETS": value}
    assert private_targets_allowed(env) is False