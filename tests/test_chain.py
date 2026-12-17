import hashlib
import json
import re
from pathlib import Path

import pytest

import importlib

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "docs" / "attestation.md"


class _Chain:
    """testthread.chain, imported when a test first uses it, so a missing module fails tests one by one."""

    def __getattr__(self, name):
        return getattr(importlib.import_module("testthread.chain"), name)


chain = _Chain()

RECORD = {"run": "r1", "passed": 2, "failed": 0, "suite": "support", "note": "caf\u00e9"}


def build(count):
    links, previous = [], chain.GENESIS
    for seq in range(1, count + 1):
        link = chain.make_link(seq, previous, {**RECORD, "run": f"r{seq}"})
        links.append(link)
        previous = link["hash"]
    return links


# ---- canonical bytes: one record, one exact byte string

def test_keys_are_sorted_and_nothing_is_padded():
    assert chain.canonical_bytes({"b": 1, "a": [True, None, "x"]}) == b'{"a":[true,null,"x"],"b":1}'


def test_text_is_utf8_not_escaped():
    assert chain.canonical_bytes({"name": "caf\u00e9"}) == '{"name":"caf\u00e9"}'.encode("utf-8")


def test_the_same_record_in_any_key_order_is_the_same_bytes():
    assert chain.canonical_bytes({"a": 1, "b": 2}) == chain.canonical_bytes({"b": 2, "a": 1})


@pytest.mark.parametrize("bad", [1.5, float("nan"), {"x": 0.1}, [2.0], {1: "non-text key"}, {"x": {1, 2}}, {"x": b"bytes"}])
def test_values_with_more_than_one_spelling_are_refused(bad):
    with pytest.raises(TypeError):
        chain.canonical_bytes(bad)


# ---- linking

def test_a_link_hashes_the_previous_hash_and_the_record():
    link = chain.make_link(1, chain.GENESIS, RECORD)
    expected = hashlib.sha256(bytes.fromhex(chain.GENESIS) + chain.canonical_bytes(RECORD)).hexdigest()
    assert link == {"seq": 1, "prev_hash": chain.GENESIS, "record": RECORD, "hash": expected}


def test_the_hash_depends_on_everything_before_it():
    first, second = build(2)
    assert second["prev_hash"] == first["hash"]
    other = chain.make_link(2, "ab" * 32, second["record"])
    assert other["hash"] != second["hash"]


def test_a_chain_of_links_verifies():
    links = build(5)
    result = chain.verify_chain(links)
    assert (result.ok, result.count, result.head, result.first_bad_seq) == (True, 5, links[-1]["hash"], None)


def test_an_empty_chain_verifies_with_the_genesis_head():
    result = chain.verify_chain([])
    assert (result.ok, result.count, result.head) == (True, 0, chain.GENESIS)


# ---- tampering is found, and found at the right place

def test_changing_one_character_of_a_record_is_found_at_that_record():
    links = build(5)
    links[2]["record"]["passed"] = 3
    result = chain.verify_chain(links)
    assert (result.ok, result.first_bad_seq) == (False, 3)
    assert "record" in result.reason.lower()


def test_rewriting_a_record_and_its_hash_breaks_the_next_link():
    links = build(5)
    links[2]["record"]["failed"] = 9
    links[2]["hash"] = chain.make_link(3, links[2]["prev_hash"], links[2]["record"])["hash"]
    result = chain.verify_chain(links)
    assert (result.ok, result.first_bad_seq) == (False, 4)


def test_a_deleted_record_leaves_a_gap():
    links = build(5)
    del links[2]
    result = chain.verify_chain(links)
    assert (result.ok, result.first_bad_seq) == (False, 4)
    assert "gap" in result.reason.lower() or "sequence" in result.reason.lower()


def test_swapped_records_are_found():
    links = build(4)
    links[1], links[2] = links[2], links[1]
    assert chain.verify_chain(links).ok is False


def test_a_chain_must_start_at_one_from_the_genesis():
    links = build(3)[1:]
    assert chain.verify_chain(links).ok is False


def test_a_slice_can_be_checked_when_you_say_where_it_starts():
    links = build(6)
    start = links[2]
    result = chain.verify_chain(links[3:], after=(start["seq"], start["hash"]))
    assert (result.ok, result.count, result.head) == (True, 3, links[-1]["hash"])


# ---- the head: the only way to notice a chopped-off end

def test_removing_the_newest_records_is_invisible_without_a_known_head():
    links = build(5)
    assert chain.verify_chain(links[:3]).ok is True  # documented limit: publish the head somewhere else


def test_a_known_head_catches_removed_or_replaced_records():
    links = build(5)
    known = links[-1]["hash"]
    assert chain.verify_chain(links, expected_head=known).ok is True
    cut = chain.verify_chain(links[:3], expected_head=known)
    assert cut.ok is False and "head" in cut.reason.lower()


# ---- the written specification and the code agree

def test_the_specification_shows_a_worked_example_the_code_reproduces():
    text = SPEC.read_text(encoding="utf-8")
    record = json.loads(re.search(r"```json\n(.*?)\n```", text, re.DOTALL).group(1))
    expected = re.search(r"`([0-9a-f]{64})`", text.split("Worked example")[1]).group(1)
    assert chain.make_link(1, chain.GENESIS, record)["hash"] == expected
