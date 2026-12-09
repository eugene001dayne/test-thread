import ipaddress
import socket
from urllib.parse import urlsplit

MAX_URL_LENGTH = 2048

# Cloud metadata addresses that are never allowed, even in allow_private mode.
_METADATA = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("100.100.100.200"),
    ipaddress.ip_address("fd00:ec2::254"),
}
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_SIX_TO_FOUR = ipaddress.ip_network("2002::/16")


class UnsafeTargetError(ValueError):
    """The address is not one the server is willing to call."""


def _unwrap(ip):
    """Return the IPv4 address hidden inside an IPv6 form, or the address itself."""
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            return ip.ipv4_mapped
        if ip in _NAT64:
            return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if ip in _SIX_TO_FOUR:
            return ipaddress.IPv4Address((int(ip) >> 80) & 0xFFFFFFFF)
    return ip


def _allowed(ip, allow_private):
    ip = _unwrap(ip)
    if ip in _METADATA:
        return False
    if ip.is_loopback:
        return allow_private
    if ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved:
        return False
    if allow_private:
        return True
    return ip.is_global


def _addresses(host, port, resolve):
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        pass
    try:
        infos = resolve(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise UnsafeTargetError("Could not resolve the host name.") from None
    addresses = []
    for info in infos:
        try:
            addresses.append(ipaddress.ip_address(info[4][0]))
        except (ValueError, IndexError, TypeError):
            raise UnsafeTargetError("The host resolved to something unreadable.") from None
    if not addresses:
        raise UnsafeTargetError("Could not resolve the host name.")
    return addresses


def check_url(url, allow_private=False, resolve=socket.getaddrinfo):
    """Return the URL if the server may call it, otherwise raise UnsafeTargetError.

    Messages never contain the URL itself, because it can carry secrets.
    """
    url = (url or "").strip()
    if not url:
        raise UnsafeTargetError("The URL is empty.")
    if len(url) > MAX_URL_LENGTH:
        raise UnsafeTargetError("The URL is too long.")

    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise UnsafeTargetError("The URL is malformed.") from None

    if parts.scheme.lower() not in ("http", "https"):
        raise UnsafeTargetError("Only http and https URLs are allowed.")
    if "@" in parts.netloc:
        raise UnsafeTargetError("URLs with credentials in them are not allowed.")
    host = parts.hostname
    if not host:
        raise UnsafeTargetError("The URL has no host.")
    if port == 0:
        raise UnsafeTargetError("The URL has an invalid port.")
    if port is None:
        port = 443 if parts.scheme.lower() == "https" else 80

    for ip in _addresses(host, port, resolve):
        if not _allowed(ip, allow_private):
            raise UnsafeTargetError(
                "The host points at a private, local or reserved network address, which is not allowed."
            )
    return url