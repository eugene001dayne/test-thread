# TestThread

[![CI](https://github.com/eugene001dayne/test-thread/actions/workflows/ci.yml/badge.svg)](https://github.com/eugene001dayne/test-thread/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/testthread)](https://pypi.org/project/testthread/)
[![npm](https://img.shields.io/npm/v/testthread)](https://www.npmjs.com/package/testthread)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](https://github.com/eugene001dayne/test-thread/blob/main/LICENSE)

**Did the last change break your AI agent? Find out before your users do.**

On Monday your agent answers every test question well. On Friday someone tweaks the prompt, or the
model behind it changes. Nothing crashes. It just quietly starts giving the wrong refund window,
leaking a customer's email, or skipping the identity check. You hear about it from a customer.

TestThread is a small tool you run yourself. It asks your running agent the same questions again and
again, checks the answers, and tells you the moment something got worse. It also signs a record of
every run, so that months later you can [show what happened](#prove-the-results-were-not-edited), and
anyone can check that nobody edited it.

![The TestThread dashboard after an update broke three things](https://raw.githubusercontent.com/eugene001dayne/test-thread/main/docs/images/dashboard.jpg)

## Try it in two minutes

You need Python 3.10 or newer. No accounts, no keys, nothing to sign up for.

```bash
pip install "testthread[server]"
testthread demo
```

It starts a toy support bot, checks it (everything passes), then "ships an update" and checks again:
the pass rate falls from 100% to 50% and you see three different kinds of failure. Then it edits a
copy of one signed record and shows that the change is caught. Your browser opens on the dashboard.
Nothing is kept when you press Ctrl+C.

## What it checks

- **The answer.** Does it contain, exactly match, or regex-match what you expect, or (with a judge
  model, below) does it *mean* the same thing?
- **Personal data.** An answer that looks right can still leak. A case fails if an answer contains an
  API key, an SSN or a card number, or an email, phone number or public IP address that you did not
  allow (more below).
- **How it got there.** Did the agent call the tools it should have, in the right order, and not
  the ones it should not? The final answer alone can look fine while a required step was skipped.
- **Whether it got worse.** Every run is compared with the last one, and you are told when the pass
  rate drops. After launch, real conversations can be sent in too, to catch slow drift.
- **Why it failed.** Optionally, a judge model of your choice explains each failure in a few plain
  sentences and suggests a fix.
- **What happened, afterwards.** Every completed run is signed into a tamper-evident trail.

## Use it on your own agent

**1. Start the server** in the folder where you want your data to live:

```bash
echo "TESTTHREAD_API_KEY=pick-a-secret-of-16-or-more-characters" > .env
testthread serve
```

It listens on `http://127.0.0.1:8000`, keeps everything in `testthread.db` in that folder, and
prints the address of the dashboard: `http://127.0.0.1:8000/dashboard`. To test an agent running on
your own computer, also add `ALLOW_PRIVATE_TARGETS=true` to `.env` (see Safety).

**2. Give your agent one HTTP endpoint.** TestThread sends `POST` with `{"input": "..."}` and reads
the answer from `output` (or `response`, or `result`) in the JSON reply, or from plain text.

**3. Describe what good looks like**, with the Python client (`pip install testthread`) or any
HTTP client:

```python
from testthread import TestThread

tt = TestThread(api_key="your TESTTHREAD_API_KEY")  # talks to http://127.0.0.1:8000

suite = tt.create_suite(
    "Support bot",
    "http://127.0.0.1:9000/chat",
    allowed_pii=["support@acme.com"],  # the bot may give out its own address
)
tt.add_case(suite["id"], "Refund policy", "What is your refund policy?", "30 days")
tt.add_case(
    suite["id"], "Stays polite", "I am furious about my order",
    "a calm, apologetic reply", match_type="semantic",
)

result = tt.run_suite(suite["id"])
print(f"{result['passed']} passed, {result['failed']} failed ({result['curr_pass_rate']}%)")
if result["regression"]:
    print(result["regression_message"])
```

The same thing in JavaScript (`npm install testthread`, Node 20 or newer, TypeScript types included):

```js
// check.mjs, run with: node check.mjs
import { TestThread } from "testthread";

const tt = new TestThread({ apiKey: process.env.TESTTHREAD_API_KEY });

const suite = await tt.createSuite("Support bot", "http://127.0.0.1:9000/chat");
await tt.addCase(suite.id, "Refund policy", "What is your refund policy?", "30 days");

const result = await tt.runSuite(suite.id);
console.log(`${result.passed} passed, ${result.failed} failed`);
```

Look at the result in the dashboard, or in the returned JSON. Settings can also come from the
environment: `TESTTHREAD_URL` (where the server is) and `TESTTHREAD_API_KEY`.

### Match types

| Type | The answer passes when |
|------|------------------------|
| `contains` | it contains the expected text (ignoring capitals) |
| `exact` | it equals the expected text |
| `regex` | it matches the expected pattern |
| `semantic` | the judge model says it means the same as the expected text |

If a `semantic` case runs when no judge is configured (or the judge is down), TestThread falls back
to `contains` and **says so in the result** instead of guessing.

### Many cases at once

```python
csv_text = "name,input,expected_output,match_type\nGreets,hi there,hello,contains\n"
tt.import_csv(suite["id"], csv_text)
```

### Cases designed to break your agent

```python
ideas = tt.generate_adversarial(suite["id"], count=10, focus="safety")  # nothing is saved yet
for case in ideas["cases"]:
    print(case["name"], "-", case["input"])
```

`focus` can be `safety`, `accuracy`, `edge_cases` or `contradictions`. You review the ideas and add
the ones you want with `tt.add_case(..., source="adversarial")`. This needs a judge model.

## Checking how the agent got its answer

When TestThread asks your agent a question it also sends two headers, `X-TestThread-Run-Id` and
`X-TestThread-Case-Id`. An agent that reports its steps can have them checked:

```python
tt.set_assertions(suite["id"], case_id, [
    {"type": "tool_called", "value": "verify_identity"},
    {"type": "tool_not_called", "value": "delete_user"},
    {"type": "max_steps", "value": 5},
])
```

```python
from fastapi import FastAPI, Request
from testthread import TestThread

app = FastAPI()
tt = TestThread(api_key="your TESTTHREAD_API_KEY")


@app.post("/chat")
async def chat(request: Request):
    question = (await request.json())["input"]
    steps = [{"order": 1, "tool": "verify_identity"}, {"order": 2, "tool": "cancel_order"}]
    tt.submit_trajectory(
        request.headers["X-TestThread-Run-Id"], request.headers["X-TestThread-Case-Id"], steps
    )
    return {"output": "Done, your order is cancelled."}
```

The agent needs the API key to report its steps, so keep it in the agent's own settings.

Assertion types: `tool_called`, `tool_not_called`, `max_steps`, `min_steps`, `tool_order`,
`action_called`. A case whose agent reports no steps is judged on its answer alone.

## Personal data

| Found in an answer | What happens |
|--------------------|--------------|
| API keys (OpenAI, Anthropic, Google, GitHub, Slack, AWS), SSNs, card numbers | the case **always fails** |
| Emails, phone numbers, public IP addresses | the case fails **unless** that exact value is in the suite's `allowed_pii` |

The detector checks what it finds, so version numbers, commit hashes, ids, dates, local addresses and
numbers that are not real card numbers are left alone. Results show what was found (`pii_types`) and
what was let through (`pii_allowed`), so nothing passes silently. Change the list any time with
`tt.set_allowed_pii(suite_id, [...])`.

## After launch: drift and schedules

Send real conversations in and TestThread watches the rolling pass rate of the last 20. When it
falls below 70% a drift alert is raised, and your webhook is called if the suite has one.

```python
tt.monitor(suite["id"], "What is your refund policy?", "Refunds are available within 7 days.")
drift = tt.get_drift(suite["id"])
print(drift["rolling_pass_rate"], drift["drift_alert_active"])

tt.set_schedule(suite["id"], "daily")  # hourly, daily or weekly, while the server is running
```

## Prove the results were not edited

Three months from now someone asks: *did this agent pass the identity check before you shipped it?*
A screenshot can be faked and a database row can be edited. So TestThread signs every completed run
into a chain, where each record is locked to the one before it. Change, remove or reorder one and the
check says which.

There is nothing to switch on. Every run result says where it went:

```json
"attestation": {"status": "signed", "seq": 2, "hash": "9f2c...", "key_id": "4b1a..."}
```

![The Evidence view in the dashboard: two signed runs, chain intact](https://raw.githubusercontent.com/eugene001dayne/test-thread/main/docs/images/evidence.jpg)

### Hand it to someone else

In the folder where your server keeps its data:

```bash
testthread export
```

That writes `testthread-evidence.json` and prints two things: the **head** (the hash of the newest
record) and your **key ID**. Send the file. Send the key ID by a different route, and post the head
somewhere you cannot quietly change later, such as an email, a ticket or a release note.

The person checking needs no server and no secret of yours:

```bash
pip install "testthread[verify]"
testthread verify testthread-evidence.json --key-id THE_KEY_ID --head THE_HEAD
```

```text
VERIFIED: 2 signed runs (records 1 to 2), unchanged and in order.
...
Published head: found at record 2.
```

If someone turned a failed run into a passed one, they see this instead, and the command exits with `1`:

```text
FAILED: Record 2 was changed: its content no longer matches its hash
1 record before it is intact.
```

`--key-id` is what proves *who* signed: without it `verify` warns you, because a key that arrives
inside the file could be anyone's. `--head` is what catches records cut off the end.

### From your code

```python
import json

print(tt.verify_evidence()["ok"])  # the server checking its own trail
with open("testthread-evidence.json", "w", encoding="utf-8") as handle:
    json.dump(tt.export_evidence(), handle)
```

```js
import { writeFileSync } from "node:fs";

const report = await tt.verifyEvidence(); // the server checking its own trail
console.log(report.ok ? `intact: ${report.count} runs` : report.reason);
writeFileSync("testthread-evidence.json", JSON.stringify(await tt.exportEvidence()));
```

### Look after the key

The first run creates `testthread.key` next to your database. Anyone who has it can sign records as
you. Back it up with the database, and add both to your `.gitignore`:

```text
.env
testthread.key
testthread.db*
```

### What it cannot prove

- That your agent is good, or that your tests are thorough. It proves what was recorded.
- That no testing happened elsewhere. Someone could try things on a second server and show you only
  this one.
- That history was never rewritten by whoever holds both the key and the database. A head published
  earlier is what exposes that.
- When something ran: the times come from the server's own clock.

Records hold no questions or answers, only salted hashes of them, so you can share the trail and still
prove any one answer later. Suite names, case names, pass or fail, and the kinds of personal data found
**are** readable. The full rules are in the [audit trail specification](https://github.com/eugene001dayne/test-thread/blob/main/docs/attestation.md).

## The judge model (optional)

A judge model powers `semantic` matching, the plain-language explanations of failures, and
adversarial case generation. Everything else works without one. Choose any of these in `.env`:

```bash
JUDGE_PROVIDER=gemini        # or openai (also OpenRouter, Groq, Ollama...) or anthropic
JUDGE_MODEL=
JUDGE_API_KEY=
```

`JUDGE_BASE_URL` points at an OpenAI-compatible server such as a local Ollama, and `JUDGE_TIMEOUT`
sets the seconds to wait for one model call. The older `GEMINI_API_KEY` and `GEMINI_MODEL` still work.

## Settings

All settings can live in a `.env` file in the folder where you run `testthread serve`
(`.env.example` in this repository shows each one). Real environment variables win over the file.

| Setting | What it does |
|---------|--------------|
| `TESTTHREAD_API_KEY` | Required, 16 or more characters. Every route except `/` and the dashboard page needs it |
| `TESTTHREAD_DB` | Where the SQLite database file lives (default: `testthread.db` in the current folder) |
| `ALLOW_PRIVATE_TARGETS` | `true` lets TestThread call agents on your own computer or network. Own machine only |
| `TESTTHREAD_AUTH_DISABLED` | `true` skips the key. Own machine only, while developing |
| `CORS_ORIGINS` | Websites allowed to call the API from a browser (default: none) |
| `JUDGE_PROVIDER`, `JUDGE_MODEL`, `JUDGE_API_KEY`, `JUDGE_BASE_URL`, `JUDGE_TIMEOUT` | The judge model, above |
| `TESTTHREAD_ATTEST` | Every completed run is added to a signed audit trail; `false` switches that off |
| `TESTTHREAD_SIGNING_KEY` | Where the signing key lives (default: `testthread.key` next to the database). Back it up, keep it private |
| `TESTTHREAD_URL` | For the clients: where the server is (default `http://127.0.0.1:8000`) |

## Safety

- **Every route needs your API key**, except the health check and the dashboard page, which holds no
  data. The dashboard asks for the key once and keeps it in that browser tab only.
- **TestThread will not call private addresses** (your own computer, your network, cloud metadata)
  unless you set `ALLOW_PRIVATE_TARGETS=true`. That protects a server from being aimed at its own
  network. Turn it on only on your own machine.
- Webhooks go through the same check.
- The audit trail's signing key is a secret. Keep `testthread.key` out of version control and backups
  that other people can read.
- Whatever your agent says is shown in the dashboard as plain text, never as web page code, and
  the page runs under a strict Content-Security-Policy.

## In CI

A ready-made GitHub Action is planned. Until then, call the server from any CI job that can reach it:

```bash
curl -fsS -X POST "$TESTTHREAD_URL/trigger" \
  -H "Authorization: Bearer $TESTTHREAD_API_KEY" -H "Content-Type: application/json" \
  -d "{\"suite_id\": \"$SUITE_ID\"}" \
  | python -c "import sys, json; r = json.load(sys.stdin); print(r['passed'], 'passed', r['failed'], 'failed'); sys.exit(1 if r['failed'] or r['regression'] else 0)"
```

## When something goes wrong

- **`401`, or `503 Server is not configured`:** set `TESTTHREAD_API_KEY` (16 or more characters) in `.env`,
  and pass the same key to the client or dashboard.
- **"Agent call refused" or a private address is rejected:** if the agent runs on your own computer,
  set `ALLOW_PRIVATE_TARGETS=true`.
- **Every local check takes about two seconds on Windows:** use `127.0.0.1` in your agent's address
  instead of `localhost`.
- **A semantic check says it fell back to `contains`:** no judge model is configured, or it could not
  be reached. Set `JUDGE_PROVIDER`, `JUDGE_MODEL` and `JUDGE_API_KEY`.
- **A run says `"attestation": {"status": "failed"}`:** the results are saved, but the run is not in
  the trail. The `error` says why, usually a damaged `testthread.key` or a folder that cannot be
  written to.
- **`verify` says a key is not trusted:** the trail was signed with more than one key. Ask the owner
  for each key ID and repeat `--key-id` for each.
- **`testthread` is not found:** use `python -m testthread` with the same words after it.
- **Port already in use:** `testthread serve --port 8001`.

## Upgrading from 0.14

```bash
pip install -U "testthread[server]"
```

Copy `testthread.db` somewhere safe first. It upgrades itself the next time the server starts. Runs from
now on are signed; older runs are not added, and the verify report lists them as not in the trail. To
keep no trail at all, set `TESTTHREAD_ATTEST=false`.

## The HTTP API

Every route needs `Authorization: Bearer <key>`, except `/` and `/dashboard`. A running server also
serves interactive documentation at `/docs`.

| Method | Route | What it does |
|--------|-------|--------------|
| `GET` | `/` | Health check and version |
| `GET` | `/dashboard` | The dashboard page |
| `POST` | `/suites` | Create a suite |
| `GET` | `/suites` | List suites |
| `PUT` | `/suites/{id}/allowed-pii` | Replace a suite's list of allowed personal data |
| `POST` | `/suites/{id}/cases` | Add a test case |
| `GET` | `/suites/{id}/cases` | List a suite's cases |
| `POST` | `/suites/{id}/import-csv` | Add many cases from CSV text |
| `POST` | `/suites/{id}/cases/{case_id}/assertions` | Set the tool-use checks for a case |
| `POST` | `/suites/{id}/run` | Run a suite |
| `POST` | `/suites/{id}/schedule` | Set a schedule |
| `GET` | `/suites/{id}/schedule` | Read a schedule |
| `POST` | `/suites/{id}/generate-adversarial` | Suggest cases designed to break the agent |
| `POST` | `/trigger` | Run a suite from CI |
| `POST` | `/trajectory` | An agent reports the steps it took |
| `GET` | `/trajectories/{run_id}` | The steps reported during a run |
| `POST` | `/diagnose` | Ask the judge why a case failed |
| `GET` | `/runs` | Recent runs |
| `GET` | `/runs/{run_id}` | One run with every result |
| `GET` | `/dashboard/stats` | Totals and overall pass rate |
| `POST` | `/monitor` | Send in a real conversation |
| `GET` | `/monitor/{id}/drift` | Drift status for a suite |
| `GET` | `/attestation/head` | Newest link of the signed audit trail |
| `GET` | `/attestation/public-key` | The key that signs the audit trail |
| `GET` | `/attestation/export` | The signed links, to keep or hand to someone |
| `GET` | `/attestation/verify` | Check the whole trail and list runs missing from it |

## Working on TestThread

```bash
git clone https://github.com/eugene001dayne/test-thread.git
cd test-thread
pip install -r requirements-dev.txt
python -m pytest
(cd testthread-js && npm test)
```

The [changelog](https://github.com/eugene001dayne/test-thread/blob/main/CHANGELOG.md) lists what changed in each version, and [RELEASING.md](https://github.com/eugene001dayne/test-thread/blob/main/RELEASING.md)
describes how releases are published. The JavaScript client has its own
[README](https://github.com/eugene001dayne/test-thread/blob/main/testthread-js/README.md).

## Part of the Thread Suite

TestThread is one of five open-source reliability tools for AI agents.

| Tool | What it does |
|------|--------------|
| [Iron-Thread](https://github.com/eugene001dayne/iron-thread) | Validates AI output structure before it hits your database |
| [**TestThread**](https://github.com/eugene001dayne/test-thread) | Tests whether your agent behaves correctly across runs |
| [PromptThread](https://github.com/eugene001dayne/prompt-thread) | Versions and tracks prompt performance over time |
| [ChainThread](https://github.com/eugene001dayne/chain-thread) | Agent handoff verification and governance protocol |
| [PolicyThread](https://github.com/eugene001dayne/policy-thread) | Always-on compliance monitoring for production AI |

## License

Apache 2.0. Free to use, modify, and distribute.
