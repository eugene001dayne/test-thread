"use strict";

// Runs the dashboard page's own script against a tiny fake browser (no jsdom, no packages),
// so we can check what it asks the server and, above all, that it never turns data into markup.

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "..", "..", "testthread", "dashboard.html"), "utf8");
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];

class FakeElement {
  constructor(tag, created) {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.className = "";
    this.hidden = false;
    this.value = "";
    this._text = "";
    if (created) created.push(tag);
  }
  get textContent() {
    return this._text + this.children.map((child) => child.textContent).join("");
  }
  set textContent(value) {
    this._text = String(value);
    this.children = [];
  }
  appendChild(child) {
    this.children.push(child);
    return child;
  }
  replaceChildren(...nodes) {
    this._text = "";
    this.children = nodes;
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }
  addEventListener(type, fn) {
    (this.listeners[type] ||= []).push(fn);
  }
  dispatch(type, event = {}) {
    for (const fn of this.listeners[type] || []) fn({ preventDefault() {}, key: "", ...event });
  }
  click() {
    this.dispatch("click");
  }
  find(predicate, found = []) {
    if (predicate(this)) found.push(this);
    this.children.forEach((child) => child.find(predicate, found));
    return found;
  }
}

function boot({ needKey = null, storedKey = null, hash = "", data }) {
  const created = [];
  const byId = new Map();
  const document = {
    createElement: (tag) => new FakeElement(tag, created),
    getElementById: (id) => {
      if (!byId.has(id)) byId.set(id, new FakeElement("div"));
      return byId.get(id);
    },
  };
  const store = new Map(storedKey ? [["testthread-api-key", storedKey]] : []);
  const calls = [];
  const replaced = [];
  const sandbox = {
    location: { hash, pathname: "/dashboard", search: "" },
    history: { replaceState: (state, title, url) => replaced.push(url) },
    document,
    sessionStorage: {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k),
    },
    fetch: async (url, options = {}) => {
      const headers = options.headers || {};
      calls.push({ url, headers });
      if (needKey && headers.Authorization !== `Bearer ${needKey}`) {
        return { ok: false, status: 401, json: async () => ({ detail: "Missing or invalid API key." }) };
      }
      const body = data(url);
      return body === undefined
        ? { ok: false, status: 404, json: async () => ({ detail: "Not found" }) }
        : { ok: true, status: 200, json: async () => body };
    },
    console,
    setTimeout,
  };
  vm.createContext(sandbox);
  vm.runInContext(script, sandbox);
  return { document, created, calls, store, replaced, id: (name) => document.getElementById(name) };
}

async function settle() {
  for (let i = 0; i < 30; i += 1) await new Promise((resolve) => setImmediate(resolve));
}

const SUITE_A = "aaaaaaaa-0000-4000-8000-000000000001";
const SUITE_B = "bbbbbbbb-0000-4000-8000-000000000002";
const HOSTILE = "<img src=x onerror=alert(1)>";

const results = {
  [`/runs/run-3`]: {
    id: "run-3", suite_id: SUITE_A, status: "completed", total: 2, passed: 1, failed: 1, curr_pass_rate: 50, prev_pass_rate: 100,
    regression: true, created_at: "2026-12-12T10:00:00+00:00",
    results: [
      { id: "r1", case_name: "greets", status: "passed", reason: null, diagnosis: null, actual_output: "hello", latency_ms: 12, pii_detected: false, pii_types: null, pii_allowed: [] },
      { id: "r2", case_name: "refunds", status: "failed", reason: `Expected 'refund' not found ${HOSTILE}`, diagnosis: "<script>alert(1)</script> try this", actual_output: HOSTILE, latency_ms: 30, pii_detected: true, pii_types: "email", pii_allowed: ["support@acme.com"], trajectory_failures: null },
    ],
  },
};

function dataset(url) {
  if (url === "/dashboard/stats") return { total_suites: 2, total_cases: 5, total_runs: 3, overall_pass_rate: 66.67 };
  if (url === "/suites") {
    return [
      { id: SUITE_A, name: HOSTILE, agent_endpoint: "http://localhost:9000/chat", schedule: "daily", schedule_enabled: true },
      { id: SUITE_B, name: "Billing bot", agent_endpoint: "http://localhost:9100/chat", schedule: null, schedule_enabled: false },
    ];
  }
  if (url === "/runs") {
    return [
      { id: "run-3", suite_id: SUITE_A, status: "completed", total: 2, passed: 1, failed: 1, curr_pass_rate: 50, prev_pass_rate: 100, regression: true, created_at: "2026-12-12T10:00:00+00:00" },
      { id: "run-2", suite_id: SUITE_B, status: "completed", total: 1, passed: 1, failed: 0, curr_pass_rate: 100, prev_pass_rate: null, regression: false, created_at: "2026-12-12T09:00:00+00:00" },
      { id: "run-1", suite_id: SUITE_A, status: "completed", total: 2, passed: 2, failed: 0, curr_pass_rate: 100, prev_pass_rate: null, regression: false, created_at: "2026-12-11T09:00:00+00:00" },
    ];
  }
  if (url === `/monitor/${SUITE_A}/drift`) return { suite_id: SUITE_A, total_submissions: 8, rolling_pass_rate: 50, drift_threshold: 70, drift_alert_active: true };
  if (url === `/monitor/${SUITE_B}/drift`) return { suite_id: SUITE_B, total_submissions: 0, rolling_pass_rate: 0, drift_threshold: 70, drift_alert_active: false };
  return results[url];
}

const allText = (page) => page.id("app").textContent + page.id("detail").textContent + page.id("banner").textContent;

// ---- connecting

test("a server with no authentication needs no login", async () => {
  const page = boot({ data: dataset });
  await settle();
  assert.equal(page.id("login").hidden, true);
  assert.equal(page.id("app").hidden, false);
  assert.ok(page.calls.length > 0);
  assert.ok(page.calls.every((call) => call.headers.Authorization === undefined));
});

test("a server that needs a key asks for it, then loads with it", async () => {
  const page = boot({ needKey: "secret-key", data: dataset });
  await settle();
  assert.equal(page.id("login").hidden, false);
  assert.equal(page.id("app").hidden, true);

  page.id("key").value = "secret-key";
  page.id("connect").click();
  await settle();
  assert.equal(page.id("login").hidden, true);
  assert.equal(page.id("app").hidden, false);
  assert.equal(page.calls.at(-1).headers.Authorization, "Bearer secret-key");
  assert.equal(page.store.get("testthread-api-key"), "secret-key");
});

test("a wrong key shows the server's explanation and is not remembered", async () => {
  const page = boot({ needKey: "secret-key", data: dataset });
  await settle();
  page.id("key").value = "nope";
  page.id("connect").click();
  await settle();
  assert.equal(page.id("login").hidden, false);
  assert.match(page.id("error").textContent, /invalid API key/);
  assert.equal(page.store.has("testthread-api-key"), false);
});

test("a key kept for this tab is used straight away", async () => {
  const page = boot({ needKey: "secret-key", storedKey: "secret-key", data: dataset });
  await settle();
  assert.equal(page.id("app").hidden, false);
  assert.equal(page.calls[0].headers.Authorization, "Bearer secret-key");
});

test("forgetting the key clears it and asks again", async () => {
  const page = boot({ needKey: "secret-key", storedKey: "secret-key", data: dataset });
  await settle();
  page.id("logout").click();
  await settle();
  assert.equal(page.store.has("testthread-api-key"), false);
  assert.equal(page.id("login").hidden, false);
  assert.equal(page.id("app").hidden, true);
});

// ---- what it shows

test("it shows the totals", async () => {
  const page = boot({ data: dataset });
  await settle();
  const text = page.id("stats").textContent;
  assert.match(text, /2/);
  assert.match(text, /66\.7%/);
});

test("it warns about a regression in a suite's latest run", async () => {
  const page = boot({ data: dataset });
  await settle();
  assert.equal(page.id("banner").hidden, false);
  assert.match(page.id("banner").textContent, /100%/);
  assert.match(page.id("banner").textContent, /50%/);
});

test("each suite shows its latest run, and 'never run' when there is none", async () => {
  const page = boot({
    data: (url) => (url === "/runs" ? [] : dataset(url)),
  });
  await settle();
  assert.match(page.id("suites").textContent, /never run/);
});

test("opening a run shows each case with its reason and diagnosis", async () => {
  const page = boot({ data: dataset });
  await settle();
  const buttons = page.id("runs").find((node) => node.tag === "button");
  assert.ok(buttons.length >= 3);
  buttons[0].click();
  await settle();
  const text = page.id("detail").textContent;
  assert.match(text, /greets/);
  assert.match(text, /refunds/);
  assert.match(text, /not found/);
  assert.match(text, /try this/);
  assert.match(text, /support@acme\.com/);
  assert.equal(page.id("detail-section").hidden, false);
});

test("drift is listed only for suites that have monitoring samples", async () => {
  const page = boot({ data: dataset });
  await settle();
  assert.equal(page.id("drift-section").hidden, false);
  const text = page.id("drift").textContent;
  assert.match(text, /50%/);
  assert.match(text, /DRIFT/i);
  assert.doesNotMatch(text, /Billing bot/);
});

// ---- hostile data

test("agent output, names and reasons are shown as text, never as markup", async () => {
  const page = boot({ data: dataset });
  await settle();
  page.id("runs").find((node) => node.tag === "button")[0].click();
  await settle();
  assert.ok(allText(page).includes(HOSTILE) || page.id("suites").textContent.includes(HOSTILE));
  assert.ok(page.id("detail").textContent.includes("<script>alert(1)</script>"));
  for (const dangerous of ["img", "script", "iframe", "style", "link", "a"]) {
    assert.equal(page.created.includes(dangerous), false, `the page created a <${dangerous}> element`);
  }
});

test("it uses only the server it came from", async () => {
  const page = boot({ data: dataset });
  await settle();
  assert.ok(page.calls.every((call) => call.url.startsWith("/")));
});

// ---- opened by `testthread demo`

test("a key in the address fragment connects without asking, and is removed from the address", async () => {
  const page = boot({ needKey: "demo-key", hash: "#key=demo-key", data: dataset });
  await settle();
  assert.equal(page.id("login").hidden, true);
  assert.equal(page.id("app").hidden, false);
  assert.equal(page.calls[0].headers.Authorization, "Bearer demo-key");
  assert.deepEqual(page.replaced, ["/dashboard"]);
});

test("a wrong key in the address fragment asks for the right one", async () => {
  const page = boot({ needKey: "demo-key", hash: "#key=old-key", data: dataset });
  await settle();
  assert.equal(page.id("login").hidden, false);
  assert.match(page.id("error").textContent, /invalid API key/);
  assert.deepEqual(page.replaced, ["/dashboard"]);
});

test("a key with special characters in the address fragment is decoded", async () => {
  const page = boot({ needKey: "a b&c", hash: "#key=a%20b%26c", data: dataset });
  await settle();
  assert.equal(page.id("app").hidden, false);
});

test("an address without a key leaves the address alone", async () => {
  const page = boot({ data: dataset });
  await settle();
  assert.deepEqual(page.replaced, []);
});
