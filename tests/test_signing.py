import importlib
import os
import re
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from testthread import chain

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "docs" / "attestation.md"

# RFC 8032, section 7.1, test 1
RFC_SEED = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
RFC_PUBLIC = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
PREFIX = b"testthread-attestation-v1\n"


class _Signing:
    """testthread.signing, imported when a test first uses it, so a missing module fails tests one by one."""

    def __getattr__(self, name):
        return getattr(importlib.import_module("testthread.signing"), name)


signing = _Signing()


def raw_public(private):
    return private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def signer_from_seed(seed_hex):
    return signing.Signer(Ed25519PrivateKey.from_private_bytes(bytes.fromhex(seed_hex)))


def signed_chain(signer, count, start=1, previous=None):
    links, previous = [], previous or chain.GENESIS
    for seq in range(start, start + count):
        link = signing.sign_link(chain.make_link(seq, previous, {"n": seq}), signer)
        links.append(link)
        previous = link["hash"]
    return links


# ---- the key

def test_the_public_key_is_derived_the_standard_way():
    signer = signer_from_seed(RFC_SEED)
    assert signer.public_key_hex == RFC_PUBLIC
    assert re.fullmatch(r"[0-9a-f]{64}", signer.key_id)
    assert signer.key_id != RFC_PUBLIC  # the id is a hash of the key, not the key


def test_the_public_part_can_be_shared():
    info = signer_from_seed(RFC_SEED).public_info()
    assert info == {"algorithm": "Ed25519", "key_id": signer_from_seed(RFC_SEED).key_id, "public_key": RFC_PUBLIC}


def test_a_new_key_is_created_once_and_then_reused(tmp_path):
    path = tmp_path / "testthread.key"
    first = signing.load_or_create_key(path)
    assert path.exists()
    second = signing.load_or_create_key(path)
    assert first.public_key_hex == second.public_key_hex


@pytest.mark.skipif(os.name == "nt", reason="Windows file permissions work differently")
def test_the_key_file_is_private_to_its_owner(tmp_path):
    path = tmp_path / "testthread.key"
    signing.load_or_create_key(path)
    assert (path.stat().st_mode & 0o777) == 0o600


def test_the_missing_folder_is_created(tmp_path):
    path = tmp_path / "a" / "b" / "testthread.key"
    signing.load_or_create_key(path)
    assert path.exists()


def test_an_unreadable_key_file_is_never_overwritten(tmp_path):
    path = tmp_path / "testthread.key"
    path.write_text("this is not a key", encoding="utf-8")
    with pytest.raises(signing.SigningKeyError):
        signing.load_or_create_key(path)
    assert path.read_text(encoding="utf-8") == "this is not a key"


def test_the_key_file_is_found_next_to_the_database_unless_told_otherwise(tmp_path):
    assert signing.default_key_path({"TESTTHREAD_DB": str(tmp_path / "data" / "my.db")}) == tmp_path / "data" / "testthread.key"
    assert signing.default_key_path({"TESTTHREAD_DB": str(tmp_path / "my.db"), "TESTTHREAD_SIGNING_KEY": str(tmp_path / "elsewhere.key")}) == tmp_path / "elsewhere.key"
    assert signing.default_key_path({}) == Path("testthread.key").resolve()


# ---- signing a hash

def test_a_signature_checks_out_with_the_public_key():
    signer = signer_from_seed(RFC_SEED)
    digest = "ab" * 32
    signature = signer.sign(digest)
    assert re.fullmatch(r"[0-9a-f]{128}", signature)
    assert signing.verify_signature(signer.public_key_hex, digest, signature) is True


def test_the_signature_follows_the_specification_exactly():
    """Ed25519 is deterministic, so the signature of a given hash can be written down and checked."""
    digest = "ab" * 32
    expected = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(RFC_SEED)).sign(PREFIX + bytes.fromhex(digest)).hex()
    assert signer_from_seed(RFC_SEED).sign(digest) == expected


def test_a_signature_does_not_work_outside_this_protocol():
    signer = signer_from_seed(RFC_SEED)
    digest = "ab" * 32
    plain_public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(RFC_PUBLIC))
    with pytest.raises(InvalidSignature):
        plain_public.verify(bytes.fromhex(signer.sign(digest)), bytes.fromhex(digest))


@pytest.mark.parametrize(
    "tamper",
    [
        lambda d, s, p: (d[:-1] + ("0" if d[-1] != "0" else "1"), s, p),
        lambda d, s, p: (d, ("0" if s[0] != "0" else "1") + s[1:], p),
        lambda d, s, p: (d, s, signer_from_seed("01" * 32).public_key_hex),
        lambda d, s, p: (d, "not hex", p),
        lambda d, s, p: ("zz", s, p),
        lambda d, s, p: (d, s[:-2], p),
        lambda d, s, p: (d, s, "short"),
    ],
)
def test_anything_wrong_is_refused_without_an_exception(tamper):
    signer = signer_from_seed(RFC_SEED)
    digest = "ab" * 32
    d, s, p = tamper(digest, signer.sign(digest), signer.public_key_hex)
    assert signing.verify_signature(p, d, s) is False


# ---- signed chains

def test_every_link_of_a_signed_chain_carries_the_key_and_a_signature():
    signer = signer_from_seed(RFC_SEED)
    link = signed_chain(signer, 1)[0]
    assert link["key_id"] == signer.key_id
    assert signing.verify_signature(signer.public_key_hex, link["hash"], link["signature"])


def test_a_signed_chain_verifies_against_the_trusted_key():
    signer = signer_from_seed(RFC_SEED)
    links = signed_chain(signer, 4)
    result = signing.verify_signed_chain(links, {signer.key_id: signer.public_key_hex})
    assert (result.ok, result.count, result.head) == (True, 4, links[-1]["hash"])


def test_a_forged_signature_is_found_at_its_record():
    signer = signer_from_seed(RFC_SEED)
    links = signed_chain(signer, 4)
    links[2]["signature"] = signer_from_seed("02" * 32).sign(links[2]["hash"])
    result = signing.verify_signed_chain(links, {signer.key_id: signer.public_key_hex})
    assert (result.ok, result.first_bad_seq) == (False, 3)
    assert "signature" in result.reason.lower()


def test_an_unsigned_link_is_refused():
    signer = signer_from_seed(RFC_SEED)
    links = signed_chain(signer, 3)
    del links[1]["signature"]
    result = signing.verify_signed_chain(links, {signer.key_id: signer.public_key_hex})
    assert (result.ok, result.first_bad_seq) == (False, 2)


def test_a_chain_rewritten_by_someone_without_the_key_cannot_be_signed_again():
    """The attacker can recompute every hash, but not the signatures."""
    signer = signer_from_seed(RFC_SEED)
    original = signed_chain(signer, 3)
    attacker = signer_from_seed("03" * 32)
    rewritten, previous = [], chain.GENESIS
    for seq, link in enumerate(original, start=1):
        record = {**link["record"], "n": 99} if seq == 2 else link["record"]
        new = chain.make_link(seq, previous, record)
        new["key_id"], new["signature"] = signer.key_id, attacker.sign(new["hash"])
        rewritten.append(new)
        previous = new["hash"]
    result = signing.verify_signed_chain(rewritten, {signer.key_id: signer.public_key_hex})
    assert result.ok is False


def test_the_chain_checks_still_apply_to_a_signed_chain():
    signer = signer_from_seed(RFC_SEED)
    links = signed_chain(signer, 4)
    links[1]["record"]["n"] = 50
    result = signing.verify_signed_chain(links, {signer.key_id: signer.public_key_hex})
    assert (result.ok, result.first_bad_seq) == (False, 2)


def test_a_known_head_is_still_enforced():
    signer = signer_from_seed(RFC_SEED)
    links = signed_chain(signer, 4)
    trusted = {signer.key_id: signer.public_key_hex}
    assert signing.verify_signed_chain(links, trusted, expected_head=links[-1]["hash"]).ok is True
    assert signing.verify_signed_chain(links[:2], trusted, expected_head=links[-1]["hash"]).ok is False


def test_keys_can_be_replaced_and_old_records_still_verify():
    old, new = signer_from_seed(RFC_SEED), signer_from_seed("04" * 32)
    first = signed_chain(old, 2)
    second = signed_chain(new, 2, start=3, previous=first[-1]["hash"])
    links = first + second
    both = {old.key_id: old.public_key_hex, new.key_id: new.public_key_hex}
    assert signing.verify_signed_chain(links, both).ok is True
    only_new = signing.verify_signed_chain(links, {new.key_id: new.public_key_hex})
    assert (only_new.ok, only_new.first_bad_seq) == (False, 1)
    assert "key" in only_new.reason.lower()


def test_a_slice_of_a_signed_chain_can_be_checked():
    signer = signer_from_seed(RFC_SEED)
    links = signed_chain(signer, 5)
    result = signing.verify_signed_chain(links[2:], {signer.key_id: signer.public_key_hex}, after=(2, links[1]["hash"]))
    assert (result.ok, result.count) == (True, 3)


# ---- the written specification

def test_the_specification_describes_the_signature_and_its_example_checks_out():
    text = SPEC.read_text(encoding="utf-8")
    assert "testthread-attestation-v1" in text and "Ed25519" in text
    section = text.split("Worked example of a signature")[1]
    digest = re.search(r"hash `([0-9a-f]{64})`", section).group(1)
    signature = re.search(r"signature `([0-9a-f]{128})`", section).group(1)
    assert signer_from_seed(RFC_SEED).sign(digest) == signature
    assert signing.verify_signature(RFC_PUBLIC, digest, signature)


# ---- installing

def test_signing_needs_the_cryptography_package_in_the_server_and_verify_extras():
    tomllib = pytest.importorskip("tomllib")
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = config["project"]["optional-dependencies"]
    assert "cryptography" in extras["server"]
    assert extras["verify"] == ["cryptography"]
