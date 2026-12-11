# testthread (JavaScript client)

**pytest for AI agents.** Test them, monitor them in production, and catch behavioural drift.

This is the JavaScript and TypeScript client for [TestThread](https://github.com/eugene001dayne/test-thread).
It has no dependencies and needs Node 20 or newer.

## 1. Start a TestThread server

The server is a Python package. In any folder:

```bash
pip install "testthread[server]"
echo "TESTTHREAD_API_KEY=pick-a-secret-of-16-or-more-characters" > .env
testthread serve
```

It listens on `http://127.0.0.1:8000` and keeps its data in `testthread.db` in that folder.

## 2. Use it from JavaScript

```bash
npm install testthread
```

```js
const TestThread = require("testthread"); // or: import TestThread from "testthread"

const tt = new TestThread({ apiKey: process.env.TESTTHREAD_API_KEY });

const suite = await tt.createSuite("Support bot", "http://localhost:9000/chat");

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

**Personal data.** A case fails if the agent's answer contains an API key, an SSN or a card number.
It also fails for an email, phone number or public IP address, unless you list that exact value as
allowed, such as the bot's own support address:

```js
await tt.setAllowedPii(suite.id, ["support@acme.com"]);
```

**Trajectories.** TestThread tells your agent which test it is answering in the
`X-TestThread-Run-Id` and `X-TestThread-Case-Id` request headers. The agent reports its steps back:

```js
await tt.submitTrajectory(runId, caseId, [{ order: 1, tool: "search" }, { order: 2, tool: "answer" }]);
```

## Errors

Every failure is a `TestThreadError` with the server's own explanation:

```js
const { TestThreadError } = require("testthread");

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
