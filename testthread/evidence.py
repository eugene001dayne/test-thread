"""Checking an exported audit trail on a computer that never ran the server. Needs only cryptography."""
import json

from testthread import attest, signing


class BundleError(Exception):
    """The file is not something that can be checked."""


def load_bundle(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            bundle = json.load(handle)
    except OSError as err:
        raise BundleError(f"Cannot read {path}: {err.strerror}") from None
    except (ValueError, RecursionError):
        bundle = None
    if not (
        isinstance(bundle, dict) and bundle.get("format") == attest.EXPORT_FORMAT
        and isinstance(bundle.get("keys"), dict) and isinstance(bundle.get("links"), list)
    ):
        raise BundleError(f"{path} is not a TestThread export")
    return bundle


def _plain(text):
    """Text that came from the file, made safe to print: nothing that could steer a terminal."""
    return "".join(c if " " <= c <= "~" else "?" for c in str(text))


def check_bundle(bundle, key_ids=(), head=None):
    """Returns (passed, lines to print). key_ids: the only keys accepted. head: a head hash that was
    published somewhere else, which the export must contain."""
    links, keys = bundle["links"], bundle["keys"]
    if not links:
        return False, ["FAILED: the export holds no records, so there is nothing to check."]
    trusted = {k: v for k, v in keys.items() if not key_ids or k in key_ids}

    after = None  # a partial export starts from what its first record says came before
    try:
        if links[0]["seq"] > 1:
            after = (links[0]["seq"] - 1, links[0]["prev_hash"])
    except (KeyError, TypeError):
        pass  # the verification below reports the damaged link

    outcome = signing.verify_signed_chain(links, trusted, after=after)
    if not outcome.ok:
        intact = "1 record before it is intact." if outcome.count == 1 else f"{outcome.count} records before it are intact."
        return False, [f"FAILED: {_plain(outcome.reason)}", intact]

    lines = [
        f"VERIFIED: {attest.describe(links)}, unchanged and in order.",
        f"Head: {outcome.head}",
        "Signed by key: " + ", ".join(sorted({link["key_id"] for link in links})),
    ]
    first, last = links[0]["seq"], links[-1]["seq"]
    if head is not None:
        places = {links[0]["prev_hash"]: first - 1, **{link["hash"]: link["seq"] for link in links}}
        if head not in places:
            return False, [
                "FAILED: the published head is not in this export. Records were removed or replaced, "
                "or the export starts after it."
            ]
        newer = last - places[head]
        lines.append(f"Published head: found at record {places[head]}" + (f" ({newer} added after it)." if newer else "."))
    else:
        lines.append("Records cut off the end cannot be seen without a published head (--head).")
    if first > 1:
        lines.append(f"This export is partial: records before record {first} were not checked.")
    if not key_ids:
        lines.append(
            "WARNING: who signed was not checked, because the key came from inside the file. "
            "Ask the owner for their key ID and run again with --key-id."
        )
    return True, lines
