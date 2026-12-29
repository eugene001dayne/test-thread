"""`testthread export` and `testthread verify`: keeping the audit trail and checking it elsewhere."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from testthread import chain, cli, signing
from testthread import server as main
from testthread.store import Store

ROOT = Path(__file__).resolve().parent.parent
FORMAT = "testthread-attestation-export-v1"


def signer():
    return signing.Signer(Ed25519PrivateKey.generate())


OWNER = signer()


def make_links(count, by=None):
    links, previous = [], chain.GENESIS
    for seq in range(1, count + 1):
        record = {"v": 1, "kind": "run", "suite": "Support bot", "run": f"run-{seq}", "total": 6, "passed": 3}
        link = signing.sign_link(chain.make_link(seq, previous, record), by or OWNER)
        links.append(link)
        previous = link["hash"]
    return links


def bundle(links, *keys):
    return {"format": FORMAT, "keys": {k.key_id: k.public_key_hex for k in keys or (OWNER,)}, "links": links}


def command(capsys, *argv):
    """Run the command line; returns (exit code, everything it printed)."""
    try:
        cli.main([str(a) for a in argv])
        code = 0
    except SystemExit as stop:
        code = stop.code
    printed = capsys.readouterr()
    return code, printed.out + printed.err


@pytest.fixture
def verify(capsys, tmp_path):
    def check(content, *options):
        path = tmp_path / "evidence.json"
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(json.dumps(content), encoding="utf-8")
        return command(capsys, "verify", path, *options)

    return check


# ---- verify

def test_an_intact_export_is_verified(verify):
    links = make_links(3)
    code, text = verify(bundle(links))
    assert code == 0, text
    assert "VERIFIED: 3 signed runs (records 1 to 3)" in text and links[-1]["hash"] in text
    assert OWNER.key_id in text
    assert "who signed was not checked" in text.lower() and "--key-id" in text


def test_naming_the_owners_key_checks_who_signed(verify):
    code, text = verify(bundle(make_links(2)), "--key-id", OWNER.key_id.upper())
    assert code == 0, text
    assert "who signed was not checked" not in text.lower()


def test_a_trail_signed_by_someone_else_is_refused(verify):
    forger = signer()
    code, text = verify(bundle(make_links(2, forger), forger), "--key-id", OWNER.key_id)
    assert code == 1 and "FAILED" in text and "not trusted" in text


def test_a_forger_cannot_borrow_the_owners_key_id(verify):
    forger = signer()
    links = [dict(link, key_id=OWNER.key_id) for link in make_links(2, forger)]
    forged = {"format": FORMAT, "keys": {OWNER.key_id: forger.public_key_hex}, "links": links}
    code, text = verify(forged, "--key-id", OWNER.key_id)
    assert code == 1 and "does not match its key id" in text


def test_a_changed_record_is_named(verify):
    links = make_links(3)
    links[1]["record"]["passed"] = 6
    code, text = verify(bundle(links))
    assert code == 1
    assert "FAILED: Record 2 was changed" in text and "1 record before it is intact" in text


def test_a_record_removed_from_the_middle_is_found(verify):
    links = make_links(3)
    del links[1]
    code, text = verify(bundle(links))
    assert code == 1 and "Sequence break" in text


def test_a_published_head_at_the_end(verify):
    links = make_links(3)
    code, text = verify(bundle(links), "--head", links[-1]["hash"])
    assert code == 0 and "Published head: found at record 3" in text


def test_an_older_published_head_still_counts_when_runs_were_added_since(verify):
    links = make_links(3)
    code, text = verify(bundle(links), "--head", links[1]["hash"])
    assert code == 0 and "Published head: found at record 2 (1 added after it)" in text


def test_records_cut_off_the_end_are_found_with_a_published_head(verify):
    links = make_links(3)
    code, text = verify(bundle(links[:2]), "--head", links[-1]["hash"])
    assert code == 1 and "published head is not in this export" in text


def test_a_partial_export_says_what_was_not_checked(verify):
    links = make_links(3)
    code, text = verify(bundle(links[1:]), "--head", links[0]["hash"])
    assert code == 0, text
    assert "records 2 to 3" in text and "before record 2 were not checked" in text
    assert "found at record 1 (2 added after it)" in text


def test_an_export_with_no_records_verifies_nothing(verify):
    code, text = verify(bundle([]))
    assert code == 1 and "no records" in text


@pytest.mark.parametrize("content", [
    b"not json", b"\xff\xfe\x00", b"[1, 2]", b'{"hello": 1}', b"[" * 100_000,
    json.dumps({"format": FORMAT, "keys": [], "links": []}).encode(),
    json.dumps({"format": FORMAT, "keys": {}, "links": "x"}).encode(),
])
def test_something_that_is_not_an_export_is_said_plainly(verify, content):
    code, text = verify(content)
    assert code == 1 and "not a TestThread export" in text


def test_a_missing_file_is_said_plainly(capsys, tmp_path):
    code, text = command(capsys, "verify", tmp_path / "nothing.json")
    assert code == 1 and "Cannot read" in text


@pytest.mark.parametrize("damage", [
    lambda links: ["a string"],
    lambda links: [dict(links[0], key_id=["x"])],
    lambda links: [dict(links[0], signature=5)],
    lambda links: [dict(links[0], seq="one")],
    lambda links: [dict(links[0], prev_hash=7)],
    lambda links: [{"seq": 1}],
])
def test_damaged_links_fail_without_a_crash(verify, damage):
    code, text = verify(bundle(damage(make_links(1))))
    assert code == 1 and "FAILED" in text


def test_a_damaged_public_key_fails_without_a_crash(verify):
    code, text = verify({"format": FORMAT, "keys": {OWNER.key_id: "zz"}, "links": make_links(1)})
    assert code == 1 and "FAILED" in text


def test_text_from_the_file_cannot_control_the_terminal(verify):
    links = [dict(make_links(1)[0], key_id="\x1b[2Jhello")]
    code, text = verify(bundle(links))
    assert code == 1 and "\x1b" not in text


def test_a_file_saved_with_a_byte_order_mark_is_read(verify):
    content = b"\xef\xbb\xbf" + json.dumps(bundle(make_links(1))).encode()
    code, text = verify(content)
    assert code == 0, text


@pytest.mark.parametrize("option", ["--head", "--key-id"])
def test_a_mistyped_hash_is_refused_up_front(verify, option):
    code, text = verify(bundle(make_links(1)), option, "abc123")
    assert code == 2 and "64" in text


def test_the_signature_check_itself_rejects_a_wrongly_labelled_key():
    forger = signer()
    links = make_links(1, forger)
    links[0]["key_id"] = OWNER.key_id
    assert not signing.verify_signed_chain(links, {OWNER.key_id: forger.public_key_hex}).ok


def in_a_fresh_python(code):
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, timeout=60)


def test_verify_needs_nothing_from_the_server(tmp_path):
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(bundle(make_links(1))), encoding="utf-8")
    result = in_a_fresh_python(
        "import sys\nfrom testthread import cli\n"
        f"cli.main(['verify', {str(path)!r}])\n"
        "assert not {'fastapi', 'uvicorn', 'pydantic', 'testthread.server'} & set(sys.modules)\n"
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_without_cryptography_verify_says_what_to_install(tmp_path):
    result = in_a_fresh_python(
        "import sys\nsys.modules['cryptography'] = None\nfrom testthread import cli\ncli.main(['verify', 'x.json'])\n"
    )
    assert result.returncode == 1
    assert 'pip install "testthread[verify]"' in result.stderr and "Traceback" not in result.stderr


# ---- export

def add_links(count, path=None):
    store = Store(path or os.environ["TESTTHREAD_DB"])
    mine = signer()
    store.add_signing_key(mine.key_id, mine.public_key_hex)
    for number in range(count):
        store.append_attestation({"run": f"run-{number}"}, f"run-{number}", lambda h: (mine.key_id, mine.sign(h)))
    head = store.attestation_head()[1]
    store.close()
    return mine, head


def test_export_saves_a_file_that_verifies(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    mine, head = add_links(2)
    code, text = command(capsys, "export")
    assert code == 0, text
    assert "2 signed runs" in text and head in text and mine.key_id in text
    saved = json.loads((tmp_path / "testthread-evidence.json").read_text(encoding="utf-8"))
    assert saved["format"] == FORMAT and [link["seq"] for link in saved["links"]] == [1, 2]
    code, text = command(capsys, "verify", "testthread-evidence.json", "--head", head, "--key-id", mine.key_id)
    assert code == 0, text


def test_export_is_the_same_as_the_server_route(capsys, tmp_path):
    add_links(2)
    out = tmp_path / "out.json"
    assert command(capsys, "export", "--out", out)[0] == 0
    assert json.loads(out.read_text(encoding="utf-8")) == TestClient(main.app).get("/attestation/export").json()


def test_export_can_start_after_a_record(capsys, tmp_path):
    add_links(3)
    out = tmp_path / "out.json"
    code, text = command(capsys, "export", "--after", 2, "--out", out)
    assert code == 0 and "1 signed run (record 3)" in text
    assert [link["seq"] for link in json.loads(out.read_text(encoding="utf-8"))["links"]] == [3]


def test_export_of_an_empty_trail_says_so(capsys, tmp_path):
    add_links(0)
    code, text = command(capsys, "export", "--out", tmp_path / "out.json")
    assert code == 0 and "no records" in text.lower()


def test_export_never_creates_a_database(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TESTTHREAD_DB")
    code, text = command(capsys, "export")
    assert code == 1 and "No TestThread database" in text
    assert list(tmp_path.iterdir()) == []


def test_export_finds_the_database_named_in_the_env_file(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TESTTHREAD_DB")
    add_links(1, tmp_path / "other.db")
    (tmp_path / ".env").write_text("TESTTHREAD_DB=other.db\n", encoding="utf-8")
    code, text = command(capsys, "export")
    assert code == 0 and "1 signed run " in text


def test_export_to_an_impossible_place_is_said_plainly(capsys, tmp_path):
    add_links(1)
    code, text = command(capsys, "export", "--out", tmp_path / "no" / "such" / "folder.json")
    assert code == 1 and "Cannot write" in text


def test_exported_files_are_not_committed_by_accident():
    assert "testthread-evidence*.json" in (ROOT / ".gitignore").read_text(encoding="utf-8").split()
