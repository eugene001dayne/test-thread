# TestThread signed audit trail: specification (work in progress)

TestThread keeps a **tamper-evident record of every completed test run**, so that anyone can later check
that results were not edited, removed or reordered. This page is the specification the code follows.
It covers the hash chain, the signatures, the storage, the run records, the HTTP routes and the offline
commands.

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
  run selectively. That is why every completed run is chained, failures included, and why sequence gaps
  are visible. A run that crashed, or ran with attestation switched off, has no link: the server's verify
  report lists such runs, an exported chain cannot.
- A chain alone can be rebuilt from scratch by whoever controls the storage. **Signatures** make
  rewriting require the signing key, and a published head makes it detectable.
- **It does not prove who signed.** The public keys in an export come from the same server as the links.
  To know the records are really someone's, get their `key_id` from them by another route and compare.
- It protects the chain, not the other database tables. Editing a stored result does not break the
  chain; it shows when the result no longer matches its hash in the record.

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

## Run records

Every run that completes appends one link. Its record (version 1):

| Field | Meaning |
|-------|---------|
| `v`, `kind` | `1` and `"run"` |
| `suite`, `suite_id`, `run` | The suite's name and id, and the run's id |
| `started_at`, `completed_at` | Times, as stored with the run |
| `total`, `passed`, `failed` | Case counts |
| `pass_permille`, `prev_pass_permille` | Pass rate in thousandths (rounded half up); the previous run's, or `null` |
| `regression` | Whether the pass rate fell |
| `judge` | The `provider` and `model` of each judge model that answered during the run |
| `cases` | One entry per case, in run order, as below |

Each case entry holds `case_id`, `name`, `match_type`, `method` (how it was judged: `exact`, `regex`,
`contains`, `semantic`, `contains_fallback` or `agent_error`), `status`, `input_hash`, `expected_hash`,
`output_hash`, `reason_hash`, `pii` (the kinds found), `pii_allowed` (how many values were let through)
and `trajectory` (`passed`, `failed` or `none`).

**Readable by anyone who has the record:** suite and case names, counts, outcomes and the kinds of
personal data found. Do not put secrets or personal data in names. **Not in the record:** the input, the
expected text, the agent's answer and the reason.

## Salted hashes

A plain hash of a short answer (a phone number, "yes") can be found by trying every possibility. So each
case of each run gets its own random 32-byte salt, kept in the local database (`hash_salt` on the result)
and **never put in the chain or an export**.

```
field key = HMAC-SHA-256( key = salt,      message = field name )
hash      = HMAC-SHA-256( key = field key, message = text as UTF-8 )
```

The field names are `input`, `expected`, `output` and `reason`. A missing text counts as empty.

**To prove what one field was,** hand over the text and that field's key. The other person computes the
hash and compares it with the signed record. The key opens that one field only, so do not hand over the
salt. `testthread.attest.field_key` and `testthread.attest.text_hash` do the two steps. The salt is also
returned with each result by the API, to anyone holding the API key, who can already read the texts.

## Runs and routes

Attestation is on unless `TESTTHREAD_ATTEST` is `false`. The run summary says what happened in
`attestation`: `signed` (with `seq`, `hash`, `key_id`), `disabled`, or `failed` (with `error`). A problem
while recording never fails the run. `GET /runs/{id}` shows the run's link, or `null`.

| Route | Returns |
|-------|---------|
| `GET /attestation/head` | `seq`, `hash` and `key_id` of the newest link. Publish the hash to pin history |
| `GET /attestation/public-key` | The current key: `algorithm`, `key_id`, `public_key` |
| `GET /attestation/export?after=N` | `format` (`testthread-attestation-export-v1`), `keys`, `links` after number N |
| `GET /attestation/verify` | `ok`, `count`, `head`, `first_bad_seq`, `reason`, `key_ids`, and the completed runs with no link (`unattested_count`, first 100 in `unattested_runs`) |

The server remembers the public key of every key that has signed (table `signing_keys`, migration 6,
append-only), so links made before a key was replaced still verify and export. A verify report that names
a `key_id` you do not recognise deserves a look.

## Keeping and checking the trail

```
testthread export                      # writes testthread-evidence.json from the local database
testthread export --after 40           # only records after number 40
testthread verify testthread-evidence.json --key-id KEYID --head HASH
```

`export` reads the database directly (the server need not be running) and prints the head hash and the key
ID. `verify` runs anywhere with `pip install "testthread[verify]"`, needs no server and no private key, and
exits with `0` only if every check passes. It names the first bad record.

- **`--key-id`** accepts only that signing key. Get it from the owner **by another route**, never from the
  file. Without it, `verify` warns that who signed was not checked. A public key is also checked against
  its own ID, so nobody can label their key with someone else's.
- **`--head`** takes a hash published earlier. It passes if that hash is anywhere in the export, so runs
  added since do not matter, but records cut off before it are found.
- A **partial export** (`--after`) says so: earlier records are not checked, and its record numbers are
  taken from the file (the number is not part of the hash; the order is).

The dashboard's **Evidence** view shows the newest records and the server's own check of the whole chain.
That is convenient, but it is the server vouching for itself: independent proof is `export` and `verify`.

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

## Worked example of a salted hash

Computed with plain `hmac`:

- salt `0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f0f`
- field `output`
- text `Your refund is on its way.`
- field key `828203103d474e52aa2a674630da9f9e37ca9a40cd790ea753a9079547cfce32`
- hash `77dab6b909392347c925a2d6e678d37d4200fd0cfb31b1b4e32655b9b25fd366`
