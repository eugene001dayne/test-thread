"""A tamper-evident chain of records: the foundation of TestThread's signed audit trail.

Each link holds a record, the hash of the link before it, and its own hash:

    hash = SHA-256( previous hash (32 raw bytes) + canonical bytes of the record )

Change any record, delete one, or reorder them, and every hash after that point stops matching.
The specification, with a worked example that the tests check, is docs/attestation.md.
"""
import hashlib
import json
from dataclasses import dataclass
from typing import Optional

GENESIS = "0" * 64  # the "previous hash" of the very first link


def _plain(value):
    """Only values with exactly one JSON spelling may be hashed: no floats, sets, bytes or non-text keys."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("record keys must be text")
        return {key: _plain(item) for key, item in value.items()}
    raise TypeError(f"{type(value).__name__} cannot be part of a signed record (use text, whole numbers, true/false, null, lists and objects)")


def canonical_bytes(value):
    """The one exact byte string a record is hashed as: sorted keys, no spaces, UTF-8 text."""
    return json.dumps(_plain(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def link_hash(prev_hash, record):
    return hashlib.sha256(bytes.fromhex(prev_hash) + canonical_bytes(record)).hexdigest()


def make_link(seq, prev_hash, record):
    return {"seq": seq, "prev_hash": prev_hash, "record": record, "hash": link_hash(prev_hash, record)}


@dataclass
class VerifyResult:
    ok: bool
    count: int
    head: str
    first_bad_seq: Optional[int] = None
    reason: str = ""


def verify_chain(links, after=None, expected_head=None):
    """Check a run of links. `after=(seq, hash)` says where a slice starts; without it the chain must
    start at 1 from the genesis. `expected_head` is a head hash published somewhere else: only it can
    reveal that the newest records were cut off."""
    expected_seq, previous = (1, GENESIS) if after is None else (after[0] + 1, after[1])
    count = 0
    for link in links:
        try:
            seq, prev_hash, record, stated = link["seq"], link["prev_hash"], link["record"], link["hash"]
        except (KeyError, TypeError):
            return VerifyResult(False, count, previous, expected_seq, f"Link {expected_seq} is malformed")
        if seq != expected_seq:
            return VerifyResult(False, count, previous, seq, f"Sequence break: expected record {expected_seq}, found {seq} (a gap, a reorder, or a wrong start)")
        if prev_hash != previous:
            return VerifyResult(False, count, previous, seq, f"Link broken: record {seq} does not follow the record before it")
        try:
            recomputed = link_hash(prev_hash, record)
        except (TypeError, ValueError):
            return VerifyResult(False, count, previous, seq, f"Record {seq} cannot be hashed")
        if recomputed != stated:
            return VerifyResult(False, count, previous, seq, f"Record {seq} was changed: its content no longer matches its hash")
        previous, expected_seq, count = stated, expected_seq + 1, count + 1
    if expected_head is not None and previous != expected_head:
        return VerifyResult(False, count, previous, None, "Head mismatch: the chain does not end where the published head says (records may have been removed or replaced)")
    return VerifyResult(True, count, previous)
