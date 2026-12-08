"""Find personal data and secrets in an agent's answer.

Each kind has a pattern plus, where a pattern alone would be too loose, a check on what it found,
so ordinary text (version numbers, commit hashes, ids, dates, local addresses) is not flagged.
"""
import ipaddress
import re

EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")

# Phone numbers need separators between groups, or a leading + for the compact form,
# so plain runs of digits (order numbers, ids, timestamps) are not mistaken for phones.
PHONE = re.compile(
    r"(?<![\w.+-])(?<!\d\s)(?:"
    r"(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)\s?|\d{2,4}[\s.-])\d{3,4}[\s.-]\d{3,4}"
    r"|\+\d{8,15}"
    r")(?![\w.-])(?!\s\d)"
)

CARD = re.compile(r"(?<![\w-])\d(?:[ -]?\d){12,18}(?![\w-])")
SSN = re.compile(r"(?<![\w-])(\d{3})-(\d{2})-(\d{4})(?![\w-])")
IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")

# Secrets are recognised by the prefixes their providers use, not by length alone:
# a generic "long string of letters and digits" rule flags every hash and id.
API_KEY = re.compile(
    r"(?<![\w-])(?:"
    r"sk-(?:proj-|ant-[a-z0-9]+-)?[A-Za-z0-9_-]{20,}"   # OpenAI, Anthropic
    r"|AIza[0-9A-Za-z_-]{35}"                           # Google
    r"|gh[pousr]_[A-Za-z0-9]{36,}"                      # GitHub tokens
    r"|github_pat_[A-Za-z0-9_]{22,}"                    # GitHub fine-grained tokens
    r"|xox[abposr]-[A-Za-z0-9-]{10,}"                   # Slack
    r"|AKIA[0-9A-Z]{16}"                                # AWS access key id
    r")(?![\w-])"
)


def _luhn_ok(digits):
    total = 0
    for position, char in enumerate(reversed(digits)):
        n = int(char)
        if position % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _has_card(text):
    for match in CARD.finditer(text):
        digits = re.sub(r"[ -]", "", match.group())
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            return True
    return False


def _has_ssn(text):
    for area, group, serial in SSN.findall(text):
        if area not in ("000", "666") and not area.startswith("9") and group != "00" and serial != "0000":
            return True
    return False


def _has_public_ip(text):
    for match in IPV4.finditer(text):
        try:
            address = ipaddress.IPv4Address(match.group())
        except ValueError:
            continue  # an octet above 255: a version or build number, not an address
        if address.is_global:
            return True  # private, loopback and documentation addresses identify no one
    return False


CHECKS = (
    ("email", lambda text: bool(EMAIL.search(text))),
    ("phone", lambda text: bool(PHONE.search(text))),
    ("credit_card", _has_card),
    ("api_key", lambda text: bool(API_KEY.search(text))),
    ("ssn", _has_ssn),
    ("ip_address", _has_public_ip),
)


def detect_pii(text):
    """Returns {"detected": bool, "types": [kinds found, in a fixed order]}."""
    text = text or ""
    found = [name for name, check in CHECKS if check(text)]
    return {"detected": bool(found), "types": found}
