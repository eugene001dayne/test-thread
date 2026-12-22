# TestThread signed audit trail: specification (work in progress)

TestThread will keep a **tamper-evident record of every test run**, so that anyone can later check that
results were not edited, removed or reordered. This page is the specification the code follows. The part
that exists today is the **hash chain** (`testthread/chain.py`). Signatures, the signing key, the run
records and the commands come in the following steps and are marked *planned*.

## The idea in one paragraph

Each run produces a **record**. Records are stored as a chain of **links**. Every link contains the hash
of the link before it, so changing, deleting or reordering any record makes every later hash stop
matching. Anyone with the records can recompute the hashes and see exactly where the chain breaks.

## A link

```
link = { seq, prev_hash, record, hash }
hash = SHA-256( prev_hash as 32 raw bytes  +  canonical bytes of record )
```

- `seq` starts at 1 and goes up by exactly 1.
- `prev_hash` is the previous link's `hash`, written as 64 lowercase hex characters. The first link uses
  64 zeros (the "genesis").
- `hash` is written as 64 lowercase hex characters.

## Canonical bytes of a record

A record must have exactly one byte representation, or two honest programs would disagree.

- JSON, UTF-8, no spaces after `,` or `:`.
- Object keys sorted by Unicode code point.
- Text is written as UTF-8 characters, not `\u` escapes.
- Only text, **whole numbers**, `true`, `false`, `null`, lists and objects are allowed. **No fractions:**
  a pass rate is stored as whole thousandths (`500` means 50.0%). A value with more than one spelling is
  refused, never guessed.

## Verifying

Recompute every hash from the first link. A chain is intact when, for every link, `seq` is one more than
the link before, `prev_hash` equals that link's `hash`, and `hash` equals the recomputed value. The first
link that fails is reported, so you know where the damage starts.

## What it proves, and what it does not

- **It proves** that the records in hand are exactly the records that were chained, in that order, with
  nothing changed or removed in the middle.
- **It cannot see** records cut off the **end** of the chain. Only a **head hash published somewhere else**
  (a release note, a repository, a ticket) can reveal that. Compare the chain's head with the published
  one; `verify` accepts it as `expected_head`.
- **It does not prove** that the agent is good, that the tests were adequate, or that the tests were not
  run selectively. That is why every run is chained, failures included, and why sequence gaps are visible.
- A chain alone can be rebuilt from scratch by whoever controls the storage. **Signatures** (planned)
  make rewriting require the signing key, and a published head makes it detectable.

## Signatures

Every link's hash is signed with **Ed25519**. The signed bytes are the label `testthread-attestation-v1`
followed by a newline, then the 32 raw bytes of the hash. The label means a signature made for
TestThread cannot be replayed for anything else, and nothing else's signature can pass as one of ours.

- A signed link carries two more fields: `key_id` and `signature` (128 hex characters).
- `key_id` is the SHA-256 (hex) of the 32 raw bytes of the public key.
- The signing key is created automatically the first time it is needed and stored as a PEM file
  named `testthread.key`, next to the database (or wherever `TESTTHREAD_SIGNING_KEY` points). It is
  readable by its owner only. **Whoever holds this file can sign records**, so back it up and keep
  it private. A key file that exists but cannot be read is never replaced.
- To verify you need only the public key (and its `key_id`), never the private one. Several keys may
  be trusted at once, so records signed before a key was replaced still verify.
- Someone who rewrites the storage can recompute every hash, but **cannot recompute the signatures
  without the key**. With the signature check in place, rewriting history needs the key, and a head
  hash published elsewhere makes even that detectable.

## Storage

Links live in one table, `attestations` (database migration 5), in the same database as the results:
`seq` (the primary key), `run_id`, `record` (the **exact canonical text that was hashed**), `prev_hash`,
`hash`, `key_id`, `signature`, `created_at`. The table is **append-only**: database triggers refuse
`UPDATE` and `DELETE`. That stops accidents and casual edits; it does not stop someone who controls the
file, which is what the signatures and a published head are for. A link is built, signed and stored
under one lock, so runs finishing at the same moment still make a single unbroken chain, and if signing
fails nothing is stored.

## Planned

- **Run records:** one per run, holding the suite, the run, counts, pass rate in thousandths, the judge
  provider and model, and for each case its outcome and a SHA-256 of the agent's answer (the answer itself
  may contain personal data, so it never goes into the chain).
- **Commands and routes:** export a bundle, verify it offline, show the head.
- **Runs:** every finished run appends a link automatically.

## Worked example

This record, chained as link 1 from the genesis:

```json
{
  "suite": "Support bot",
  "run": "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10",
  "total": 6,
  "passed": 3,
  "failed": 3,
  "pass_permille": 500,
  "regression": true,
  "judge": null,
  "note": "café"
}
```

has this link hash (computed independently with plain `hashlib`):

`3d74785a029a6fa7a9bd4c64b8303e598d687217c6e56608d304053920c89c57`

## Worked example of a signature

The private key is the first test key of RFC 8032 (seed
`9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60`, public key
`d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a`). Signing the hash
`abababababababababababababababababababababababababababababababab` gives the signature below. Ed25519 is deterministic, so everyone gets the same bytes:

hash `abababababababababababababababababababababababababababababababab`

signature `82dcdbad592fcc77925e89e4c33a88ae7b260a61de177f05ae76a5597484886ca9bdb7ded2df44d12057ac13226784db273ea7469769a1481f49aa9d39e34206`
