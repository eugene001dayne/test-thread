"""The Python client's four ways into the audit trail."""
import httpx
import pytest

from testthread import TestThread


@pytest.mark.parametrize("call, path", [
    (lambda tt: tt.attestation_head(), "/attestation/head"),
    (lambda tt: tt.attestation_public_key(), "/attestation/public-key"),
    (lambda tt: tt.export_evidence(), "/attestation/export?after=0"),
    (lambda tt: tt.export_evidence(after=40), "/attestation/export?after=40"),
    (lambda tt: tt.verify_evidence(), "/attestation/verify"),
])
def test_the_client_asks_the_right_route(call, path):
    seen = []

    def answer(request):
        seen.append((request.method, request.url.raw_path.decode()))
        return httpx.Response(200, json={"ok": True})

    with TestThread(api_key="k", transport=httpx.MockTransport(answer)) as tt:
        assert call(tt) == {"ok": True}
    assert seen == [("GET", path)]
