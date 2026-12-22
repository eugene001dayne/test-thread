import sqlite3
import threading
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from testthread import chain, signing
from testthread.store import MIGRATIONS, Store

ROOT = Path(__file__).resolve().parent.parent
RECORD = {"suite": "Support bot", "run": "r1", "total": 6, "passed": 6, "failed": 0, "pass_permille": 1000}


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.db")
    yield s
    s.close()


@pytest.fixture
def signer():
    return signing.Signer(Ed25519PrivateKey.generate())


def sign_with(signer):
    return lambda hash_hex: (signer.key_id, signer.sign(hash_hex))


def append(store, signer, record=None, run_id="r1"):
    return store.append_attestation(record or RECORD, run_id, sign_with(signer))


# ---- the table

def test_a_new_database_has_the_audit_trail_table(store):
    assert store.schema_version == len(MIGRATIONS) >= 5
    assert store.attestation_head() == (0, chain.GENESIS)
    assert store.list_attestations() == []
    assert store.count_attestations() == 0


def test_a_version_four_database_is_upgraded_and_keeps_its_data(tmp_path):
    path = tmp_path / "v4.db"
    old = sqlite3.connect(path)
    for script in MIGRATIONS[:4]:
        old.executescript(script)
    old.execute("PRAGMA user_version = 4")
    old.execute(
        "INSERT INTO test_suites (id, name, agent_endpoint, created_at) VALUES ('s1', 'kept', 'http://8.8.8.8/x', '2026-01-01')"
    )
    old.commit()
    old.close()
    upgraded = Store(path)
    assert upgraded.schema_version == len(MIGRATIONS)
    assert [s["name"] for s in upgraded.list_suites()] == ["kept"]
    assert upgraded.count_attestations() == 0
    upgraded.close()


# ---- appending

def test_the_first_link_starts_from_the_genesis(store, signer):
    link = append(store, signer)
    assert (link["seq"], link["prev_hash"]) == (1, chain.GENESIS)
    assert link["hash"] == chain.link_hash(chain.GENESIS, RECORD)
    assert (link["key_id"], link["run_id"]) == (signer.key_id, "r1")
    assert signing.verify_signature(signer.public_key_hex, link["hash"], link["signature"])


def test_each_link_follows_the_one_before(store, signer):
    first = append(store, signer)
    second = append(store, signer, {**RECORD, "run": "r2"}, "r2")
    assert (second["seq"], second["prev_hash"]) == (2, first["hash"])
    assert store.attestation_head() == (2, second["hash"])


def test_the_record_is_stored_as_the_exact_text_that_was_hashed(store, signer):
    append(store, signer, {"b": 1, "a": "caf\u00e9"})
    raw = store._db.execute("SELECT record FROM attestations").fetchone()[0]
    assert raw == '{"a":"caf\u00e9","b":1}'


def test_a_stored_chain_verifies_end_to_end(store, signer):
    for n in range(1, 6):
        append(store, signer, {**RECORD, "run": f"r{n}"}, f"r{n}")
    links = store.list_attestations()
    assert [link["seq"] for link in links] == [1, 2, 3, 4, 5]
    assert links[0]["record"] == {**RECORD, "run": "r1"}
    result = signing.verify_signed_chain(links, {signer.key_id: signer.public_key_hex})
    assert (result.ok, result.count) == (True, 5)


def test_a_record_with_a_fraction_is_refused_and_leaves_no_trace(store, signer):
    append(store, signer)
    with pytest.raises(TypeError):
        append(store, signer, {"rate": 0.5})
    assert store.count_attestations() == 1


def test_if_signing_fails_nothing_is_stored(store):
    def broken(hash_hex):
        raise RuntimeError("the key is unavailable")

    with pytest.raises(RuntimeError):
        store.append_attestation(RECORD, "r1", broken)
    assert (store.count_attestations(), store.attestation_head()) == (0, (0, chain.GENESIS))


def test_many_threads_appending_at_once_still_make_one_unbroken_chain(store, signer):
    def worker(offset):
        for n in range(10):
            append(store, signer, {**RECORD, "run": f"t{offset}-{n}"}, f"t{offset}-{n}")

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    links = store.list_attestations()
    assert [link["seq"] for link in links] == list(range(1, 81))
    assert chain.verify_chain(links).ok is True


def test_the_chain_survives_closing_and_reopening(tmp_path, signer):
    first = Store(tmp_path / "t.db")
    link = append(first, signer)
    first.close()
    second = Store(tmp_path / "t.db")
    assert second.attestation_head() == (1, link["hash"])
    next_link = append(second, signer, {**RECORD, "run": "r2"}, "r2")
    assert next_link["prev_hash"] == link["hash"]
    second.close()


# ---- reading

def test_links_can_be_read_in_pages(store, signer):
    for n in range(1, 8):
        append(store, signer, {**RECORD, "run": f"r{n}"}, f"r{n}")
    assert [l["seq"] for l in store.list_attestations(after_seq=4)] == [5, 6, 7]
    assert [l["seq"] for l in store.list_attestations(after_seq=1, limit=3)] == [2, 3, 4]


def test_the_link_for_a_run_can_be_found(store, signer):
    append(store, signer)
    append(store, signer, {**RECORD, "run": "r2"}, "r2")
    assert store.attestation_for_run("r2")["seq"] == 2
    assert store.attestation_for_run("nope") is None


# ---- no quiet edits

def test_a_stored_record_cannot_be_updated_or_deleted_by_accident(store, signer):
    append(store, signer)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store._db.execute("UPDATE attestations SET record = '{}' WHERE seq = 1")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store._db.execute("DELETE FROM attestations WHERE seq = 1")
    assert store.count_attestations() == 1


# ---- the key stays out of git

def test_signing_keys_are_never_committed():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").split()
    assert "*.key" in lines
