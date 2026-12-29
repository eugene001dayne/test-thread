"""Turns a finished run into the record that goes into the signed chain. Rules: docs/attestation.md.

The record holds no raw input, expected text, agent output or reason, only keyed hashes of them. Each
case of each run has its own random salt, kept in the local database and never put in the chain, so a
short answer (a phone number, "yes") cannot be found by trying every possibility. The owner can still
prove what one text was by handing over the text and that field's key.
"""
import hashlib
import hmac
import secrets

RECORD_VERSION = 1
EXPORT_FORMAT = "testthread-attestation-export-v1"


def describe(links):
    """"3 signed runs (records 1 to 3)"."""
    first, last = links[0]["seq"], links[-1]["seq"]
    if len(links) == 1:
        return f"1 signed run (record {first})"
    return f"{len(links)} signed runs (records {first} to {last})"


def build_export(store, after=0):
    """The links after record `after`, with the public keys that signed them."""
    links = store.list_attestations(after_seq=after)
    known = store.signing_keys()
    used = {link["key_id"] for link in links}
    return {"format": EXPORT_FORMAT, "keys": {k: known[k] for k in sorted(used) if k in known}, "links": links}


def new_salt():
    return secrets.token_hex(32)


def field_key(salt_hex, field):
    """The key for one field of one case: it opens that field's hash and no other."""
    return hmac.new(bytes.fromhex(salt_hex), field.encode("utf-8"), hashlib.sha256).hexdigest()


def text_hash(key_hex, text):
    return hmac.new(bytes.fromhex(key_hex), (text or "").encode("utf-8"), hashlib.sha256).hexdigest()


def _permille(passed, total):
    """A pass rate in whole thousandths, rounded half up, with no fractions on the way."""
    return (passed * 1000 + total // 2) // total if total else 0


def _trajectory(passed):
    if passed is None:
        return "none"
    return "passed" if passed else "failed"


def _case(case, result, method):
    def hashed(field, text):
        return text_hash(field_key(result["hash_salt"], field), text)

    return {
        "case_id": case["id"],
        "name": case["name"],
        "match_type": case["match_type"],
        "method": method,
        "status": result["status"],
        "input_hash": hashed("input", case["input"]),
        "expected_hash": hashed("expected", case["expected_output"]),
        "output_hash": hashed("output", result["actual_output"]),
        "reason_hash": hashed("reason", result["reason"]),
        "pii": sorted(result["pii_types"].split(", ")) if result["pii_types"] else [],
        "pii_allowed": len(result["pii_allowed"] or []),
        "trajectory": _trajectory(result["trajectory_passed"]),
    }


def run_record(suite, run, cases, results, methods, judges, previous):
    """cases, results and methods are in run order; previous is the suite's last completed run, or None."""
    return {
        "v": RECORD_VERSION,
        "kind": "run",
        "suite": suite["name"],
        "suite_id": suite["id"],
        "run": run["id"],
        "started_at": run["created_at"],
        "completed_at": run["completed_at"],
        "total": run["total"],
        "passed": run["passed"],
        "failed": run["failed"],
        "pass_permille": _permille(run["passed"], run["total"]),
        "regression": bool(run["regression"]),
        "prev_pass_permille": None if previous is None else _permille(previous["passed"], previous["total"]),
        "judge": [{"provider": provider, "model": model} for provider, model in judges],
        "cases": [_case(*each) for each in zip(cases, results, methods)],
    }
