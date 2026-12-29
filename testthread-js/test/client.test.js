"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

const TestThread = require("..");

const SUITE = "3f2b8c1e-5d7a-4b9e-8a61-0c9d2e4f7a10";
const CASE = "11111111-2222-4333-8444-555555555555";
const RUN = "99999999-8888-4777-8666-555555555555";

// A fake TestThread server: remembers every request and answers with whatever it is told to.
async function fakeServer(reply = { status: 200, body: { ok: true } }) {
  const requests = [];
  const server = http.createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const raw = Buffer.concat(chunks).toString("utf8");
      requests.push({ method: req.method, path: req.url, headers: req.headers, raw });
      if (reply.hang) return; // never answers
      const body = typeof reply.body === "string" ? reply.body : JSON.stringify(reply.body);
      res.writeHead(reply.status, { "Content-Type": typeof reply.body === "string" ? "text/plain" : "application/json" });
      res.end(body);
    });
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const url = `http://127.0.0.1:${server.address().port}`;
  return {
    url,
    requests,
    get last() { return requests[requests.length - 1]; },
    sent() { return JSON.parse(this.last.raw); },
    close: () => { server.closeAllConnections?.(); return new Promise((resolve) => server.close(resolve)); },
  };
}

async function withServer(reply, run) {
  const server = await fakeServer(reply);
  try {
    await run(server);
  } finally {
    await server.close();
  }
}

function withEnv(values, run) {
  const saved = {};
  for (const name of ["TESTTHREAD_URL", "TESTTHREAD_API_KEY"]) {
    saved[name] = process.env[name];
    delete process.env[name];
  }
  Object.assign(process.env, values);
  try {
    return run();
  } finally {
    for (const [name, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
  }
}

// ---- where it connects, and how it identifies itself

test("it talks to a server on this computer by default", () => {
  withEnv({}, () => assert.equal(new TestThread().baseUrl, "http://127.0.0.1:8000"));
});

test("the address can come from the environment, and an argument wins", () => {
  withEnv({ TESTTHREAD_URL: "http://tt.internal:9000/" }, () => {
    assert.equal(new TestThread().baseUrl, "http://tt.internal:9000");
    assert.equal(new TestThread({ baseUrl: "http://other:1" }).baseUrl, "http://other:1");
  });
});

test("the old style, new TestThread(baseUrl, geminiKey), still works", () => {
  withEnv({}, () => {
    const tt = new TestThread("http://old-style:8000/", "judge-key");
    assert.equal(tt.baseUrl, "http://old-style:8000");
    assert.equal(tt.geminiKey, "judge-key");
  });
});

test("the API key is sent as a bearer token", async () => {
  await withServer(undefined, async (server) => {
    await new TestThread({ baseUrl: server.url, apiKey: "secret-key-1234567" }).health();
    assert.equal(server.last.headers.authorization, "Bearer secret-key-1234567");
  });
});

test("the API key can come from the environment", async () => {
  await withServer(undefined, async (server) => {
    await withEnv({ TESTTHREAD_API_KEY: "from-the-environment-1" }, () =>
      new TestThread({ baseUrl: server.url }).health()
    );
    assert.equal(server.last.headers.authorization, "Bearer from-the-environment-1");
  });
});

test("without a key no authorization header is sent", async () => {
  await withServer(undefined, async (server) => {
    await withEnv({}, () => new TestThread({ baseUrl: server.url }).health());
    assert.equal(server.last.headers.authorization, undefined);
  });
});

// ---- what each call sends

test("createSuite can carry an allowlist", async () => {
  await withServer(undefined, async (server) => {
    await new TestThread({ baseUrl: server.url }).createSuite("s", "http://a/chat", null, null, ["support@acme.com"]);
    assert.equal(server.last.method, "POST");
    assert.equal(server.last.path, "/suites");
    assert.deepEqual(server.sent().allowed_pii, ["support@acme.com"]);
  });
});

test("createSuite without an allowlist sends none", async () => {
  await withServer(undefined, async (server) => {
    await new TestThread({ baseUrl: server.url }).createSuite("s", "http://a/chat");
    assert.equal("allowed_pii" in server.sent(), false);
  });
});

test("the allowlist can be replaced", async () => {
  await withServer(undefined, async (server) => {
    await new TestThread({ baseUrl: server.url }).setAllowedPii(SUITE, ["a@acme.com"]);
    assert.equal(server.last.method, "PUT");
    assert.equal(server.last.path, `/suites/${SUITE}/allowed-pii`);
    assert.deepEqual(server.sent(), { allowed_pii: ["a@acme.com"] });
  });
});

test("trajectory assertions are sent as a list", async () => {
  await withServer(undefined, async (server) => {
    const assertions = [{ type: "tool_called", value: "search" }];
    await new TestThread({ baseUrl: server.url }).setAssertions(SUITE, CASE, assertions);
    assert.equal(server.last.path, `/suites/${SUITE}/cases/${CASE}/assertions`);
    assert.deepEqual(server.sent(), assertions);
  });
});

test("an agent can report its trajectory", async () => {
  await withServer(undefined, async (server) => {
    const steps = [{ order: 1, tool: "search" }];
    await new TestThread({ baseUrl: server.url }).submitTrajectory(RUN, CASE, steps, "c");
    assert.equal(server.last.path, "/trajectory");
    assert.deepEqual(server.sent(), { run_id: RUN, case_id: CASE, steps, case_name: "c" });
  });
});

test("trajectories of a run can be read", async () => {
  await withServer({ status: 200, body: [] }, async (server) => {
    assert.deepEqual(await new TestThread({ baseUrl: server.url }).getTrajectories(RUN), []);
    assert.equal(server.last.method, "GET");
    assert.equal(server.last.path, `/trajectories/${RUN}`);
  });
});

test("a CSV is sent as plain text", async () => {
  await withServer(undefined, async (server) => {
    const csv = "name,input,expected_output\na,b,c\n";
    await new TestThread({ baseUrl: server.url }).importCsv(SUITE, csv);
    assert.equal(server.last.path, `/suites/${SUITE}/import-csv`);
    assert.equal(server.last.raw, csv);
    assert.match(server.last.headers["content-type"], /^text\/csv/);
  });
});

test("running a suite forwards the judge key", async () => {
  await withServer(undefined, async (server) => {
    await new TestThread({ baseUrl: server.url, geminiKey: "judge-key" }).runSuite(SUITE);
    assert.equal(server.last.path, `/suites/${SUITE}/run`);
    assert.deepEqual(server.sent(), { gemini_key: "judge-key" });
  });
});

const routes = [
  ["listSuites", (tt) => tt.listSuites(), "GET", "/suites"],
  ["listCases", (tt) => tt.listCases(SUITE), "GET", `/suites/${SUITE}/cases`],
  ["addCase", (tt) => tt.addCase(SUITE, "n", "i", "e"), "POST", `/suites/${SUITE}/cases`],
  ["listRuns", (tt) => tt.listRuns(), "GET", "/runs"],
  ["getRun", (tt) => tt.getRun(RUN), "GET", `/runs/${RUN}`],
  ["stats", (tt) => tt.stats(), "GET", "/dashboard/stats"],
  ["getDrift", (tt) => tt.getDrift(SUITE), "GET", `/monitor/${SUITE}/drift`],
  ["monitor", (tt) => tt.monitor(SUITE, "i", "o"), "POST", "/monitor"],
  ["setSchedule", (tt) => tt.setSchedule(SUITE, "daily"), "POST", `/suites/${SUITE}/schedule`],
  ["getSchedule", (tt) => tt.getSchedule(SUITE), "GET", `/suites/${SUITE}/schedule`],
  ["diagnose", (tt) => tt.diagnose("i", "e", "a"), "POST", "/diagnose"],
  ["generateAdversarial", (tt) => tt.generateAdversarial(SUITE), "POST", `/suites/${SUITE}/generate-adversarial`],
];

for (const [name, call, method, path] of routes) {
  test(`${name} reaches ${method} ${path.replace(SUITE, ":suite").replace(RUN, ":run")}`, async () => {
    await withServer(undefined, async (server) => {
      await call(new TestThread({ baseUrl: server.url }));
      assert.equal(server.last.method, method);
      assert.equal(server.last.path, path);
    });
  });
}

// ---- when something goes wrong

test("a server error carries the server's explanation", async () => {
  const reply = { status: 400, body: { detail: "allowed_pii rejected: '123-45-6789' is not allowed" } };
  await withServer(reply, async (server) => {
    const tt = new TestThread({ baseUrl: server.url });
    await assert.rejects(tt.setAllowedPii(SUITE, ["123-45-6789"]), (err) => {
      assert.ok(err instanceof TestThread.TestThreadError);
      assert.ok(err instanceof Error);
      assert.equal(err.statusCode, 400);
      assert.match(err.detail, /123-45-6789/);
      assert.match(err.message, /400/);
      assert.match(err.message, /allowed_pii rejected/);
      return true;
    });
  });
});

test("a validation error list is readable", async () => {
  const detail = [{ loc: ["body", "name"], msg: "Field required", type: "missing" }];
  await withServer({ status: 422, body: { detail } }, async (server) => {
    await assert.rejects(new TestThread({ baseUrl: server.url }).createSuite("s", "http://a/chat"), /name: Field required/);
  });
});

test("an answer that is not JSON still gives a clear error", async () => {
  await withServer({ status: 502, body: "Bad gateway" }, async (server) => {
    await assert.rejects(new TestThread({ baseUrl: server.url }).health(), (err) => {
      assert.equal(err.statusCode, 502);
      assert.match(err.message, /Bad gateway/);
      return true;
    });
  });
});

test("a wrong key says so", async () => {
  await withServer({ status: 401, body: { detail: "Missing or invalid API key." } }, async (server) => {
    await assert.rejects(new TestThread({ baseUrl: server.url }).health(), (err) => {
      assert.equal(err.statusCode, 401);
      assert.match(err.message, /api key/i);
      return true;
    });
  });
});

test("an unreachable server says how to start it", async () => {
  const closed = await fakeServer();
  const url = closed.url;
  await closed.close(); // nothing listens on this port any more
  await assert.rejects(new TestThread({ baseUrl: url }).health(), (err) => {
    assert.equal(err.statusCode, null);
    assert.match(err.message, /127\.0\.0\.1/);
    assert.match(err.message, /testthread serve/);
    return true;
  });
});

test("a server that never answers is given up on", async () => {
  await withServer({ hang: true }, async (server) => {
    const tt = new TestThread({ baseUrl: server.url, timeoutMs: 150 });
    await assert.rejects(tt.health(), /did not answer/);
  });
});

for (const [name, call, path] of [
  ["attestationHead", (tt) => tt.attestationHead(), "/attestation/head"],
  ["attestationPublicKey", (tt) => tt.attestationPublicKey(), "/attestation/public-key"],
  ["exportEvidence", (tt) => tt.exportEvidence(), "/attestation/export?after=0"],
  ["exportEvidence after a record", (tt) => tt.exportEvidence(40), "/attestation/export?after=40"],
  ["verifyEvidence", (tt) => tt.verifyEvidence(), "/attestation/verify"],
]) {
  test(`${name} asks the right route`, async () => {
    await withServer({ status: 200, body: { ok: true } }, async (server) => {
      const tt = new TestThread({ baseUrl: server.url, apiKey: "k" });
      assert.deepEqual(await call(tt), { ok: true });
      assert.equal(server.last.method, "GET");
      assert.equal(server.last.path, path);
    });
  });
}
