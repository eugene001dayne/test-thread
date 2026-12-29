"""Signing keys and signatures for the audit trail. The rules are in docs/attestation.md.

A link's hash is signed with Ed25519. The signed bytes are a fixed label plus the 32 raw bytes of the
hash, so a signature made for TestThread cannot be reused for anything else.
"""
import hashlib
import os
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from testthread.chain import VerifyResult, verify_chain

PREFIX = b"testthread-attestation-v1\n"
ALGORITHM = "Ed25519"
KEY_FILE = "testthread.key"


class SigningKeyError(Exception):
    """The signing key file exists but cannot be used. It is never overwritten."""


def _raw_public(public_key):
    return public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


class Signer:
    def __init__(self, private_key):
        self._private = private_key
        raw = _raw_public(private_key.public_key())
        self.public_key_hex = raw.hex()
        self.key_id = hashlib.sha256(raw).hexdigest()

    def sign(self, hash_hex):
        return self._private.sign(PREFIX + bytes.fromhex(hash_hex)).hex()

    def public_info(self):
        return {"algorithm": ALGORITHM, "key_id": self.key_id, "public_key": self.public_key_hex}


def verify_signature(public_key_hex, hash_hex, signature_hex):
    """True only for a valid signature. Anything malformed is simply False, never an exception."""
    try:
        public = bytes.fromhex(public_key_hex)
        digest = bytes.fromhex(hash_hex)
        signature = bytes.fromhex(signature_hex)
        if len(public) != 32 or len(digest) != 32 or len(signature) != 64:
            return False
        Ed25519PublicKey.from_public_bytes(public).verify(signature, PREFIX + digest)
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def default_key_path(env):
    """TESTTHREAD_SIGNING_KEY if set, else next to the database, else in the current folder."""
    explicit = env.get("TESTTHREAD_SIGNING_KEY")
    if explicit:
        return Path(explicit)
    database = env.get("TESTTHREAD_DB")
    if database:
        return Path(os.path.abspath(database)).parent / KEY_FILE
    return Path(KEY_FILE).resolve()


def load_or_create_key(path):
    """Load the signing key, or create one the first time. A file that exists but is not a usable
    key is an error, and is left exactly as it was."""
    path = Path(path)
    if path.exists():
        try:
            key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        except (ValueError, TypeError) as err:
            raise SigningKeyError(f"{path} is not a usable signing key ({err}). It was left untouched.") from None
        if not isinstance(key, Ed25519PrivateKey):
            raise SigningKeyError(f"{path} is not an Ed25519 key. It was left untouched.")
        return Signer(key)
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # owner only; never replaces a file
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(pem)
    return Signer(key)


def _key_id_of(public_key_hex):
    try:
        return hashlib.sha256(bytes.fromhex(public_key_hex)).hexdigest()
    except (ValueError, TypeError):
        return None


def sign_link(link, signer):
    return {**link, "key_id": signer.key_id, "signature": signer.sign(link["hash"])}


def verify_signed_chain(links, trusted_keys, after=None, expected_head=None):
    """The chain checks of chain.verify_chain, plus: every link is signed, by a key in `trusted_keys`
    ({key_id: public key hex}), and every signature is valid."""
    structure = verify_chain(links, after=after)
    if not structure.ok:
        return structure
    for index, link in enumerate(links):
        seq, key_id, signature = link["seq"], link.get("key_id"), link.get("signature")
        if not key_id or not signature:
            return VerifyResult(False, index, link["prev_hash"], seq, f"Record {seq} is not signed")
        public_key = trusted_keys.get(key_id) if isinstance(key_id, str) else None
        if public_key is None:
            return VerifyResult(False, index, link["prev_hash"], seq, f"Record {seq} was signed with a key that is not trusted (key id {str(key_id)[:12]}...)")
        if _key_id_of(public_key) != key_id:  # otherwise anyone could label their key with another's id
            return VerifyResult(False, index, link["prev_hash"], seq, f"The public key given for record {seq} does not match its key id")
        if not verify_signature(public_key, link["hash"], signature):
            return VerifyResult(False, index, link["prev_hash"], seq, f"The signature on record {seq} is not valid")
    return verify_chain(links, after=after, expected_head=expected_head)
