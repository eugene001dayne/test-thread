from urllib.parse import urlsplit

METHODS = ["GET", "POST", "OPTIONS"]
HEADERS = ["Authorization", "Content-Type"]


def _invalid(item):
    return ValueError(
        f"CORS_ORIGINS has an invalid origin: {item!r}. "
        "Use scheme://host[:port], for example https://app.example.com."
    )


def _normalize(item):
    if any(ch.isspace() for ch in item):
        raise _invalid(item)
    try:
        parts = urlsplit(item)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise _invalid(item) from None
    scheme = parts.scheme.lower()
    valid = (
        scheme in ("http", "https")
        and host
        and not parts.username
        and not parts.password
        and parts.path in ("", "/")
        and not parts.query
        and not parts.fragment
    )
    if not valid:
        raise _invalid(item)
    shown_host = f"[{host}]" if ":" in host else host
    return f"{scheme}://{shown_host}" + (f":{port}" if port else "")


def parse_cors_origins(raw):
    """Turn the CORS_ORIGINS setting into a clean list. Nothing configured means no origins."""
    items = [part.strip() for part in (raw or "").split(",")]
    items = [part for part in items if part]
    if "*" in items:
        if items == ["*"]:
            return ["*"]
        raise ValueError("CORS_ORIGINS: '*' cannot be combined with other origins.")
    origins = []
    for item in items:
        origin = _normalize(item)
        if origin not in origins:
            origins.append(origin)
    return origins


def cors_options(env):
    return {
        "allow_origins": parse_cors_origins(env.get("CORS_ORIGINS")),
        "allow_credentials": False,
        "allow_methods": list(METHODS),
        "allow_headers": list(HEADERS),
    }