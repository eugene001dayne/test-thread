# Changelog

## Unreleased

### Added
- The foundation of a **signed, tamper-evident audit trail**: a hash chain (`testthread/chain.py`) and
  its written specification (`docs/attestation.md`). Changing, deleting or reordering any record is
  found, and the first broken record is named.
- **Signatures for the audit trail** (`testthread/signing.py`): Ed25519 signing key created
  automatically and stored privately next to the database, signed links, and verification that
  names the first bad record. New dependency `cryptography` (in `testthread[server]`, and alone in
  `testthread[verify]`).
- **Storage for the audit trail** (database migration 5): an append-only `attestations` table, with
  functions to append a signed link, read the chain in pages, and find the link for a run. Existing
  databases upgrade in place.
- **Every completed run is now signed into the audit trail.** The run result has an `attestation` entry
  and `GET /runs/{id}` shows the link. The record holds no inputs or answers, only salted hashes of them
  (database migration 6). A signing key, `testthread.key`, appears next to your database on the first
  run: back it up and keep it private. `TESTTHREAD_ATTEST=false` switches the trail off. A problem while
  recording never fails a run.
- Routes `GET /attestation/head`, `/attestation/public-key`, `/attestation/export` and
  `/attestation/verify`.
- **`testthread export` and `testthread verify`.** Save the signed trail to a file and check it on any
  computer with `pip install "testthread[verify]"`, with no server and no private key. `--key-id` checks
  who signed, and `--head` finds records cut off since a head you published.
- **An Evidence view in the dashboard**, showing the newest signed runs and whether the chain is intact.
- `testthread demo` now ends by editing a copy of a signed record and showing that it is caught.
- Verification refuses a public key filed under a key ID that is not its own.

## [0.14.0] - 2026-12-15

Something to look at, something to try, and a README that tells the truth.

### Added
- **A built-in dashboard** at `/dashboard` (open `http://127.0.0.1:8000/dashboard` while `testthread serve`
  is running). Read-only: totals, each suite's latest run, a regression banner, recent runs with every
  case's reason, diagnosis and agent answer, and production drift. It asks for your API key once and
  keeps it in that browser tab only. Everything that comes from your agents is shown as plain text,
  and the page runs under a strict Content-Security-Policy.
- `testthread serve` prints the dashboard address.
- **`testthread demo`**, a two-minute tour with no accounts and no setup. It starts a toy support bot
  and a private TestThread server (temporary data, random API key), checks the bot, "ships an update"
  that breaks three things, and checks it again: a regression, a wrong fact, customer data leaking into
  an answer that otherwise looks right, and a required step (an identity check) skipped. It prints the
  story and opens the dashboard already signed in. `--no-browser`, `--no-wait` and `--port` are available.

### Changed
- **The README is rewritten** for the current version: a plain-language story, a two-minute start
  (`testthread demo`), the dashboard screenshot, personal-data and tool-use checks explained, a
  troubleshooting list, and a route table. Tests keep it honest: every command, setting, client
  method, link and route it mentions must exist, and every route must be listed.
- `testthread demo` words the regression line more simply.

### Fixed
- **Judge answers cut off mid-sentence.** The Gemini adapter read only the first part of a reply, so an
  answer the model sent in several parts was truncated (the diagnosis in the dashboard ended in the
  middle of a sentence). It now joins all the answer parts and ignores the model's private reasoning.
  When a model really does stop at its output limit, the answer ends with an explicit
  "cut off" note, for Gemini, Anthropic and OpenAI-compatible servers alike.
- Diagnoses are requested as short plain text (at most five sentences), so they read well in the
  dashboard and the API.

## [0.13.0] - 2026-12-11

TestThread now runs on its own: one install, no outside database, no hosted service needed.

### Changed (read this before upgrading)
- **The server is in the package.** `pip install "testthread[server]"`, then `testthread serve`.
  A plain `pip install testthread` is still just the light Python client. Python 3.10 or newer.
- **Data lives in a local SQLite file** (`testthread.db`, or wherever `TESTTHREAD_DB` points).
  Supabase is gone, along with `SUPABASE_URL` and `SUPABASE_KEY`.
- **An API key is required** on every route except `/`. Set `TESTTHREAD_API_KEY` (16+ characters).
- **Settings come from the `.env` file in the folder you run `testthread serve` in.**
- **Personal data in answers is judged more carefully.** Version numbers, commit hashes, ids, dates
  and local addresses are no longer flagged. API keys, SSNs and card numbers always fail a case.
  Emails, phone numbers and public IP addresses fail too, unless the suite lists that exact value
  in `allowed_pii`. Results show what was found (`pii_types`) and what was allowed (`pii_allowed`).
- **The Python client** talks to `http://127.0.0.1:8000` by default (or `TESTTHREAD_URL`), sends
  `api_key` (or `TESTTHREAD_API_KEY`), and raises `TestThreadError` with the server's explanation.

### Added
- `testthread serve`, with startup warnings about unsafe settings.
- Agents receive `X-TestThread-Run-Id` and `X-TestThread-Case-Id` headers, so they can report
  their steps and trajectory assertions finally work.
- `PUT /suites/{id}/allowed-pii`, `allowed_pii` on suite creation, and matching client methods.
- Client methods: `set_assertions`, `submit_trajectory`, `get_trajectories`, `import_csv`.

### JavaScript client (npm `testthread@0.13.0`)
- Rewritten for the current server: defaults to `http://127.0.0.1:8000`, sends `apiKey` (or
  `TESTTHREAD_API_KEY`), raises `TestThreadError` with the server's explanation, and has the same new
  methods as the Python client. No dependencies (uses Node's built-in `fetch`), Node 20 or newer,
  and TypeScript types are included. `new TestThread(baseUrl, geminiKey)` still works.

### Fixed
- A run that crashes is marked failed instead of staying "running" forever.
- An agent that errors or times out fails that case; the rest of the run carries on.
- A judge model that is down is asked once per run, not once per case.
- Scheduled runs: one broken suite no longer stops the others, and a laptop that slept catches up.
- Drift detection counts the newest sample, so the fifth bad sample raises the alarm, not the sixth.
- Scheduling an unknown suite returns 404 instead of pretending to work.
- Trajectory steps the runner cannot read are refused up front.
