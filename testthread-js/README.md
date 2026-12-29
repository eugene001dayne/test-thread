# testthread (JavaScript client)

**pytest for AI agents.** Test them, monitor them in production, and catch behavioural drift.

This is the JavaScript and TypeScript client for [TestThread](https://github.com/eugene001dayne/test-thread).
It has no dependencies and needs Node 20 or newer.

Someone tweaks a prompt, or the model behind your agent changes. Nothing crashes. It just starts giving
the wrong refund window or skipping the identity check. TestThread asks your running agent the same
questions again, tells you what got worse, and signs a record of every run that others can check.

![The TestThread dashboard after an update broke three things](https://raw.githubusercontent.com/eugene001dayne/test-thread/main/docs/images/dashboard.jpg)

## 1. Start a TestThread server

The server is a Python package (Python 3.10 or newer). To see it work first, run
`pip install "testthread[server]"` and then `testthread demo`. To use it, in any folder:

```bash
pip install "testthread[server]"
echo "TESTTHREAD_API_KEY=pick-a-secret-of-16-or-more-characters" > .env
echo "ALLOW_PRIVATE_TARGETS=true" >> .env   # only if your agent runs on this computer
testthread serve
```

It listens on `http://127.0.0.1:8000` and keeps its data in `testthread.db` in that folder.

## 2. Use it from JavaScript

Your agent needs one HTTP endpoint: TestThread sends `POST` with `{"input": "..."}` and reads `output`
from the reply.

```bash
npm install testthread
```

```js
// check.mjs, run with: node check.mjs
import { TestThread } from "testthread"; // CommonJS: const TestThread = require("testthread")

const tt = new TestThread({ apiKey: process.env.TESTTHREAD_API_KEY });

const suite = await tt.createSuite("Support bot", "http://127.0.0.1:9000/chat");

await tt.addCase(suite.id, "Greets people", "hi there", "hello");
await tt.addCase(suite.id, "Gives a refund answer", "can I get a refund?", "a clear refund policy", "semantic");

const run = await tt.runSuite(suite.id);
console.log(`${run.passed}/${run.total} passed`);
if (run.regression) console.log(run.regression_message);
```

Settings can also come from the environment: `TESTTHREAD_URL` (default `http://127.0.0.1:8000`)
and `TESTTHREAD_API_KEY`.

## What you can do

| | |
|---|---|
| Suites and cases | `createSuite`, `listSuites`, `addCase`, `listCases`, `importCsv` |
| Run and read results | `runSuite`, `listRuns`, `getRun`, `stats` |
| Personal data | `createSuite(..., allowedPii)`, `setAllowedPii` |
| Tool-use checks | `setAssertions`, `submitTrajectory`, `getTrajectories` |
| Production monitoring | `monitor`, `getDrift` |
| Scheduling | `setSchedule`, `getSchedule` |
| Find problems | `diagnose`, `generateAdversarial` |
| Audit trail | `attestationHead`, `attestationPublicKey`, `exportEvidence`, `verifyEvidence` |

**Personal data.** A case fails if the agent's answer contains an API key, an SSN or a card number.
It also fails for an email, phone number or public IP address, unless you list that exact value as
allowed, such as the bot's own support address:

```js
await tt.setAllowedPii(suite.id, ["support@acme.com"]);
```

**Trajectories.** TestThread tells your agent which test it is answering in the
`X-TestThread-Run-Id` and `X-TestThread-Case-Id` request headers. The agent reports its steps back:

```js
// inside your agent; runId and caseId are the values of those two headers
await tt.submitTrajectory(runId, caseId, [{ order: 1, tool: "search" }, { order: 2, tool: "answer" }]);
```

## Prove the results were not edited

Every completed run is signed into a chain on the server, and `run.attestation` says where it went.
Change, remove or reorder a record and the check says which.

```js
import { writeFileSync } from "node:fs";

console.log(run.attestation); // { status: "signed", seq: 1, hash: "...", key_id: "..." }

const report = await tt.verifyEvidence(); // the server checking its own trail
console.log(report.ok ? `intact: ${report.count} runs` : report.reason);

// Save the trail to hand to someone else
writeFileSync("testthread-evidence.json", JSON.stringify(await tt.exportEvidence()));
```

![The Evidence view in the dashboard: two signed runs, chain intact](https://raw.githubusercontent.com/eugene001dayne/test-thread/main/docs/images/evidence.jpg)

For proof that does not rely on your server, the other person checks the file on their own computer
with the Python command line:

```bash
pip install "testthread[verify]"
testthread verify testthread-evidence.json --key-id THE_KEY_ID --head THE_HEAD
```

On the server machine, `testthread export` writes the same file and prints the key ID and the head:

```bash
testthread export
```

Give the checker the key ID by a different route from the file (`--key-id` proves who signed), and post
the head somewhere you cannot quietly change (`--head` catches records cut off the end).

**Look after the key.** The server creates `testthread.key` next to its database. Back it up, and add
`testthread.key`, `testthread.db*` and `.env` to your `.gitignore`.

**What it cannot prove:** that your agent is good or your tests thorough, that no testing happened on
another server, or when something ran (the times are the server's own clock). Records hold salted
hashes of questions and answers, not the text; suite and case names are readable. Details:
[audit trail specification](https://github.com/eugene001dayne/test-thread/blob/main/docs/attestation.md).

## Errors

Every failure is a `TestThreadError` with the server's own explanation:

```js
import { TestThreadError } from "testthread";

try {
  await tt.setAllowedPii(suite.id, ["123-45-6789"]);
} catch (err) {
  if (err instanceof TestThreadError) console.log(err.statusCode, err.detail);
}
```

`statusCode` is `null` when the server could not be reached; the message then says how to start it.

## TypeScript

Types are included. Nothing to install.

## Licence

Apache-2.0
