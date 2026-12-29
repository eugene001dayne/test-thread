"use strict";

const DEFAULT_URL = "http://127.0.0.1:8000";

/** The server refused a request, or could not be reached. `statusCode` is null in the second case. */
class TestThreadError extends Error {
  constructor(message, { statusCode = null, detail = null } = {}) {
    super(message);
    this.name = "TestThreadError";
    this.statusCode = statusCode;
    this.detail = detail;
  }
}

// The server's own explanation of what went wrong, as readable text.
function explain(data, text) {
  if (data === null || data === undefined) return text.trim() || "no explanation given";
  const detail = typeof data === "object" && !Array.isArray(data) && "detail" in data ? data.detail : data;
  if (Array.isArray(detail)) {
    return detail
      .map((entry) => {
        if (entry === null || typeof entry !== "object") return String(entry);
        const where = (entry.loc || []).filter((part) => part !== "body").join(".");
        return where ? `${where}: ${entry.msg}` : String(entry.msg);
      })
      .join("; ");
  }
  return typeof detail === "string" ? detail : JSON.stringify(detail);
}

const seg = encodeURIComponent;

class TestThread {
  /**
   * new TestThread({ baseUrl, apiKey, geminiKey, timeoutMs })
   * The older new TestThread(baseUrl, geminiKey) still works.
   * Settings can also come from TESTTHREAD_URL and TESTTHREAD_API_KEY.
   */
  constructor(first, second) {
    const options = first !== null && typeof first === "object" ? first : { baseUrl: first, geminiKey: second };
    const env = process.env;
    this.baseUrl = String(options.baseUrl || env.TESTTHREAD_URL || DEFAULT_URL).replace(/\/+$/, "");
    this.geminiKey = options.geminiKey || null;
    this.apiKey = options.apiKey || env.TESTTHREAD_API_KEY || null;
    this.timeoutMs = options.timeoutMs === undefined ? 120000 : options.timeoutMs;
    this._fetch = options.fetch || globalThis.fetch;
  }

  async _request(method, path, { json, body, contentType } = {}) {
    const headers = {};
    if (this.apiKey) headers.Authorization = `Bearer ${this.apiKey}`;
    if (json !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(json);
    } else if (contentType) {
      headers["Content-Type"] = contentType;
    }

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);
    let response;
    let text;
    try {
      response = await this._fetch(`${this.baseUrl}${path}`, { method, headers, body, signal: controller.signal });
      text = await response.text();
    } catch (err) {
      if (err && err.name === "AbortError") {
        throw new TestThreadError(
          `TestThread at ${this.baseUrl} did not answer within ${this.timeoutMs / 1000} seconds. ` +
            "A big suite can take a while: raise it with new TestThread({ timeoutMs })."
        );
      }
      const reason = (err && err.cause && err.cause.code) || (err && err.name) || "error";
      throw new TestThreadError(
        `Could not reach TestThread at ${this.baseUrl} (${reason}). ` +
          "Is the server running? Start it with: testthread serve"
      );
    } finally {
      clearTimeout(timer);
    }

    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch (_) {
      data = null;
    }
    if (!response.ok) {
      const detail = explain(data, text);
      throw new TestThreadError(`TestThread answered ${response.status}: ${detail}`, {
        statusCode: response.status,
        detail,
      });
    }
    return data;
  }

  _get(path) {
    return this._request("GET", path);
  }

  _post(path, json = {}) {
    return this._request("POST", path, { json });
  }

  _put(path, json = {}) {
    return this._request("PUT", path, { json });
  }

  // ── Suites ─────────────────────────────────────────────────────────────────

  /**
   * allowedPii: emails, phone numbers or public IPs this agent may return (its own support
   * address, say). API keys, SSNs and card numbers always fail a case.
   */
  createSuite(name, agentEndpoint, description = null, webhookUrl = null, allowedPii = null) {
    const body = { name, agent_endpoint: agentEndpoint, description, webhook_url: webhookUrl };
    if (allowedPii !== null && allowedPii !== undefined) body.allowed_pii = allowedPii;
    return this._post("/suites", body);
  }

  listSuites() {
    return this._get("/suites");
  }

  /** Replace a suite's allowlist. Pass an empty array to clear it. */
  setAllowedPii(suiteId, allowedPii) {
    return this._put(`/suites/${seg(suiteId)}/allowed-pii`, { allowed_pii: allowedPii });
  }

  // ── Cases ──────────────────────────────────────────────────────────────────

  addCase(suiteId, name, input, expectedOutput, matchType = "contains", description = null, source = "manual") {
    return this._post(`/suites/${seg(suiteId)}/cases`, {
      name,
      input,
      expected_output: expectedOutput,
      match_type: matchType,
      description,
      source,
    });
  }

  listCases(suiteId) {
    return this._get(`/suites/${seg(suiteId)}/cases`);
  }

  /** Add many cases at once. Columns: name, input, expected_output (and optionally match_type, description). */
  importCsv(suiteId, csvText) {
    return this._request("POST", `/suites/${seg(suiteId)}/import-csv`, {
      body: csvText,
      contentType: "text/csv",
    });
  }

  /** Check which tools the agent used, e.g. [{ type: "tool_called", value: "search" }]. */
  setAssertions(suiteId, caseId, assertions) {
    return this._post(`/suites/${seg(suiteId)}/cases/${seg(caseId)}/assertions`, assertions);
  }

  // ── Run ────────────────────────────────────────────────────────────────────

  runSuite(suiteId) {
    return this._post(`/suites/${seg(suiteId)}/run`, { gemini_key: this.geminiKey });
  }

  // ── Trajectories ───────────────────────────────────────────────────────────

  /**
   * Called by the agent while it handles a test case. TestThread sends the ids to the agent in
   * the X-TestThread-Run-Id and X-TestThread-Case-Id headers.
   */
  submitTrajectory(runId, caseId, steps, caseName = null) {
    return this._post("/trajectory", { run_id: runId, case_id: caseId, steps, case_name: caseName });
  }

  getTrajectories(runId) {
    return this._get(`/trajectories/${seg(runId)}`);
  }

  // ── Adversarial generation ─────────────────────────────────────────────────

  /** Cases designed to break your agent, for review. Nothing is saved automatically. */
  generateAdversarial(suiteId, count = 5, focus = "edge_cases") {
    return this._post(`/suites/${seg(suiteId)}/generate-adversarial`, { count, focus });
  }

  // ── Production monitoring ──────────────────────────────────────────────────

  monitor(suiteId, input, actualOutput) {
    return this._post("/monitor", { suite_id: suiteId, input, actual_output: actualOutput });
  }

  getDrift(suiteId) {
    return this._get(`/monitor/${seg(suiteId)}/drift`);
  }

  // ── Schedule ───────────────────────────────────────────────────────────────

  setSchedule(suiteId, schedule, enabled = true) {
    return this._post(`/suites/${seg(suiteId)}/schedule`, { schedule, schedule_enabled: enabled });
  }

  getSchedule(suiteId) {
    return this._get(`/suites/${seg(suiteId)}/schedule`);
  }

  // ── Diagnose ───────────────────────────────────────────────────────────────

  diagnose(input, expectedOutput, actualOutput) {
    return this._post("/diagnose", { input, expected_output: expectedOutput, actual_output: actualOutput });
  }

  // ── Runs ───────────────────────────────────────────────────────────────────

  getRun(runId) {
    return this._get(`/runs/${seg(runId)}`);
  }

  listRuns() {
    return this._get("/runs");
  }

  // ── Signed audit trail ─────────────────────────────────────────────────────

  /** The newest signed record. Publish its hash to pin the history before it. */
  attestationHead() {
    return this._get("/attestation/head");
  }

  attestationPublicKey() {
    return this._get("/attestation/public-key");
  }

  /** The signed records after number `after`. Save it as JSON and check it with `testthread verify`. */
  exportEvidence(after = 0) {
    return this._get(`/attestation/export?after=${seg(after)}`);
  }

  /** The server's own check of the whole trail, with the completed runs that are missing from it. */
  verifyEvidence() {
    return this._get("/attestation/verify");
  }

  // ── Stats ──────────────────────────────────────────────────────────────────

  stats() {
    return this._get("/dashboard/stats");
  }

  health() {
    return this._get("/");
  }
}

module.exports = TestThread;
module.exports.TestThread = TestThread;
module.exports.TestThreadError = TestThreadError;
module.exports.default = TestThread;
