import socket

import pytest

from testthread.netguard import UnsafeTargetError, check_url

PUBLIC = "8.8.8.8"


def resolver(mapping):
    def resolve(host, port, *args, **kwargs):
        if host not in mapping:
            raise socket.gaierror(8, "Name or service not known")
        results = []
        for ip in mapping[host]:
            if ":" in ip:
                results.append((socket.AF_INET6, socket.SOCK_STREAM, 6, "", (ip, port or 0, 0, 0)))
            else:
                results.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0)))
        return results

    return resolve


HOSTS = resolver(
    {
        "agent.example.com": [PUBLIC],
        "internal.example.com": ["10.0.0.5"],
        "localhost": ["127.0.0.1"],
        "mixed.example.com": [PUBLIC, "10.0.0.5"],
        "metadata.example.com": ["169.254.169.254"],
        "2130706433": ["127.0.0.1"],
        "0x7f.1": ["127.0.0.1"],
        "017700000001": ["127.0.0.1"],
    }
)


def test_public_http_and_https_urls_are_allowed():
    for url in ("https://agent.example.com/chat", "http://agent.example.com:8080/v1/run?x=1"):
        assert check_url(url, resolve=HOSTS) == url


@pytest.mark.parametrize(
    "url",
    [
        "ftp://agent.example.com/x",
        "file:///etc/passwd",
        "gopher://agent.example.com/",
        "javascript:alert(1)",
        "//agent.example.com/x",
        "agent.example.com/x",
        "",
        "   ",
    ],
)
def test_only_http_and_https_urls_are_allowed(url):
    with pytest.raises(UnsafeTargetError):
        check_url(url, resolve=HOSTS)


@pytest.mark.parametrize(
    "url",
    [
        "https://user:hunter2@agent.example.com/x",
        "https://agent.example.com@evil.example.com/x",
        "https://@agent.example.com/x",
    ],
)
def test_credentials_in_the_url_are_rejected_and_never_echoed(url):
    with pytest.raises(UnsafeTargetError) as info:
        check_url(url, resolve=HOSTS)
    assert "hunter2" not in str(info.value)


@pytest.mark.parametrize(
    "url",
    [
        "http:///path",
        "http://agent.example.com:99999/",
        "http://agent.example.com:abc/",
        "https://agent.example.com/" + "a" * 3000,
    ],
)
def test_malformed_urls_are_rejected(url):
    with pytest.raises(UnsafeTargetError):
        check_url(url, resolve=HOSTS)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/",
        "http://10.0.0.5/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/",
        "http://0.0.0.0/",
        "http://224.0.0.1/",
        "http://[::1]/",
        "http://[fe80::1]/",
        "http://[fc00::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:169.254.169.254]/",
    ],
)
def test_private_and_internal_literal_addresses_are_blocked(url):
    with pytest.raises(UnsafeTargetError):
        check_url(url, resolve=HOSTS)


@pytest.mark.parametrize(
    "url",
    [
        "http://internal.example.com/",
        "http://localhost:8000/",
        "http://metadata.example.com/",
        "http://mixed.example.com/",
    ],
)
def test_names_that_resolve_to_internal_addresses_are_blocked(url):
    with pytest.raises(UnsafeTargetError):
        check_url(url, resolve=HOSTS)


@pytest.mark.parametrize("url", ["http://2130706433/", "http://0x7f.1/", "http://017700000001/"])
def test_disguised_numeric_hosts_are_judged_by_what_they_resolve_to(url):
    with pytest.raises(UnsafeTargetError):
        check_url(url, resolve=HOSTS)


def test_unresolvable_names_are_rejected_without_crashing():
    with pytest.raises(UnsafeTargetError) as info:
        check_url("https://does-not-exist.example.com/", resolve=HOSTS)
    assert "resolve" in str(info.value).lower()


def test_allow_private_permits_localhost_and_lan_addresses():
    for url in (
        "http://127.0.0.1:8000/",
        "http://localhost:3000/chat",
        "http://10.0.0.5/",
        "http://192.168.1.20:9000/",
        "http://[::1]:8000/",
        "http://internal.example.com/",
    ):
        assert check_url(url, allow_private=True, resolve=HOSTS) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.example.com/",
        "http://[::ffff:169.254.169.254]/",
        "http://0.0.0.0/",
        "http://224.0.0.1/",
        "http://[fe80::1]/",
        "ftp://agent.example.com/",
        "https://user:pw@agent.example.com/",
    ],
)
def test_allow_private_still_blocks_metadata_and_nonsense(url):
    with pytest.raises(UnsafeTargetError):
        check_url(url, allow_private=True, resolve=HOSTS)


def test_the_error_is_a_value_error():
    with pytest.raises(ValueError):
        check_url("ftp://agent.example.com/", resolve=HOSTS)


@pytest.mark.parametrize("url", ["http://[64:ff9b::7f00:1]/", "http://[2002:7f00:1::]/"])
def test_ipv4_hidden_inside_ipv6_forms_is_judged_as_ipv4(url):
    with pytest.raises(UnsafeTargetError):
        check_url(url, resolve=HOSTS)


def test_messages_never_contain_the_url():
    for url in ("https://user:hunter2@agent.example.com/x", "http://10.0.0.5/secret-path"):
        with pytest.raises(UnsafeTargetError) as info:
            check_url(url, resolve=HOSTS)
        assert "hunter2" not in str(info.value)
        assert "secret-path" not in str(info.value)
        assert "10.0.0.5" not in str(info.value)