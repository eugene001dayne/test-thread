import socket

import httpx

from testthread.netguard import check_url

_TRUE_WORDS = {"1", "true", "yes", "on"}


def private_targets_allowed(env):
    """True only if ALLOW_PRIVATE_TARGETS is set to a clearly affirmative word."""
    return str(env.get("ALLOW_PRIVATE_TARGETS") or "").strip().lower() in _TRUE_WORDS


def safe_post(url, json, timeout, allow_private=False, resolve=socket.getaddrinfo, transport=None, headers=None):
    """POST JSON to a URL, but only after the address passes the URL guard.

    Redirects are never followed, because a public address can redirect to an internal one.
    """
    check_url(url, allow_private=allow_private, resolve=resolve)
    with httpx.Client(transport=transport, timeout=timeout, follow_redirects=False) as client:
        return client.post(url, json=json, headers=headers)