export interface TestThreadOptions {
  /** Where the server runs. Default: TESTTHREAD_URL, or http://127.0.0.1:8000 */
  baseUrl?: string;
  /** The server's TESTTHREAD_API_KEY. Default: the TESTTHREAD_API_KEY environment variable. */
  apiKey?: string;
  /** A key for the judge model, forwarded when running a suite. */
  geminiKey?: string;
  /** Give up on a request after this long. Default: 120000 (two minutes). */
  timeoutMs?: number;
  /** A custom fetch, for tests or unusual environments. */
  fetch?: typeof fetch;
}

export type MatchType = "contains" | "exact" | "regex" | "semantic";
export type Schedule = "hourly" | "daily" | "weekly";
export type AdversarialFocus = "safety" | "accuracy" | "edge_cases" | "contradictions";

export type TrajectoryAssertion =
  | { type: "tool_called" | "tool_not_called" | "action_called"; value: string }
  | { type: "max_steps" | "min_steps"; value: number }
  | { type: "tool_order"; value: string | string[] };

export interface TrajectoryStep {
  order?: number;
  tool?: string;
  action?: string;
  [key: string]: unknown;
}

export interface Suite {
  id: string;
  name: string;
  description: string | null;
  agent_endpoint: string;
  webhook_url: string | null;
  allowed_pii: string[];
  schedule: Schedule | null;
  schedule_enabled: boolean;
  last_scheduled_run: string | null;
  created_at: string;
}

export interface TestCase {
  id: string;
  suite_id: string;
  name: string;
  description: string | null;
  input: string;
  expected_output: string;
  match_type: MatchType;
  source: string;
  created_at: string;
}

export interface CaseResult {
  id: string;
  run_id: string;
  case_id: string;
  case_name: string;
  status: "passed" | "failed";
  actual_output: string | null;
  reason: string | null;
  diagnosis: string | null;
  latency_ms: number | null;
  pii_detected: boolean;
  /** Everything found, as a comma-separated list. */
  pii_types: string | null;
  /** Values found but allowed by the suite's allowlist. */
  pii_allowed: string[];
  trajectory_passed: boolean | null;
  trajectory_failures: string[] | null;
  /** The secret that opens this result's hashes in the audit trail. Null for runs before 0.15.0. */
  hash_salt: string | null;
  [key: string]: unknown;
}

/** What happened when a finished run was added to the signed audit trail. */
export type Attestation =
  | { status: "signed"; seq: number; hash: string; key_id: string }
  | { status: "disabled" }
  | { status: "failed"; error: string };

/** A run's place in the audit trail. */
export interface AttestationLink {
  seq: number;
  hash: string;
  prev_hash: string;
  key_id: string;
  signature: string;
  created_at: string;
}

export interface EvidenceExport {
  format: "testthread-attestation-export-v1";
  keys: Record<string, string>;
  links: (AttestationLink & { run_id: string; record: Record<string, unknown> })[];
}

export interface EvidenceReport {
  ok: boolean;
  count: number;
  head: string;
  first_bad_seq: number | null;
  reason: string | null;
  key_ids: string[];
  unattested_count: number;
  unattested_runs: string[];
}

export interface RunSummary {
  run_id: string;
  suite_id: string;
  status: string;
  total: number;
  passed: number;
  failed: number;
  avg_latency_ms: number;
  estimated_cost_usd: number;
  curr_pass_rate: number;
  prev_pass_rate: number | null;
  regression: boolean;
  regression_message: string | null;
  results: CaseResult[];
  attestation: Attestation;
}

export class TestThreadError extends Error {
  /** The HTTP status, or null when the server could not be reached. */
  statusCode: number | null;
  /** The server's own explanation. */
  detail: string | null;
}

export class TestThread {
  constructor(options?: TestThreadOptions);
  /** The older form. */
  constructor(baseUrl?: string, geminiKey?: string);

  static TestThreadError: typeof TestThreadError;

  baseUrl: string;

  createSuite(name: string, agentEndpoint: string, description?: string | null, webhookUrl?: string | null, allowedPii?: string[] | null): Promise<Suite>;
  listSuites(): Promise<Suite[]>;
  setAllowedPii(suiteId: string, allowedPii: string[]): Promise<{ suite_id: string; allowed_pii: string[] }>;

  addCase(suiteId: string, name: string, input: string, expectedOutput: string, matchType?: MatchType, description?: string | null, source?: string): Promise<TestCase>;
  listCases(suiteId: string): Promise<TestCase[]>;
  importCsv(suiteId: string, csvText: string): Promise<{ imported: number; skipped: number; cases: string[] }>;
  setAssertions(suiteId: string, caseId: string, assertions: TrajectoryAssertion[]): Promise<{ case_id: string; assertions: TrajectoryAssertion[] }>;

  runSuite(suiteId: string): Promise<RunSummary>;

  submitTrajectory(runId: string, caseId: string, steps: TrajectoryStep[], caseName?: string | null): Promise<{ trajectory_id: string; steps: number }>;
  getTrajectories(runId: string): Promise<unknown[]>;

  generateAdversarial(suiteId: string, count?: number, focus?: AdversarialFocus): Promise<{ suite_id: string; focus: string; generated_count: number; cases: Partial<TestCase>[]; note: string }>;

  monitor(suiteId: string, input: string, actualOutput: string): Promise<{ result_id: string; passed: boolean; drift_detected: boolean; reason: string | null }>;
  getDrift(suiteId: string): Promise<{ rolling_pass_rate: number; drift_alert_active: boolean; [key: string]: unknown }>;

  setSchedule(suiteId: string, schedule: Schedule, enabled?: boolean): Promise<{ suite_id: string; schedule: Schedule; schedule_enabled: boolean }>;
  getSchedule(suiteId: string): Promise<{ schedule: Schedule | null; schedule_enabled: boolean; last_scheduled_run: string | null }>;

  diagnose(input: string, expectedOutput: string, actualOutput: string): Promise<{ diagnosis: string }>;

  getRun(runId: string): Promise<Omit<RunSummary, "attestation"> & { results: CaseResult[]; attestation: AttestationLink | null }>;
  listRuns(): Promise<unknown[]>;

  attestationHead(): Promise<{ seq: number; hash: string; key_id: string | null }>;
  attestationPublicKey(): Promise<{ algorithm: string; key_id: string; public_key: string }>;
  exportEvidence(after?: number): Promise<EvidenceExport>;
  verifyEvidence(): Promise<EvidenceReport>;

  stats(): Promise<{ total_suites: number; total_cases: number; total_runs: number; overall_pass_rate: number }>;
  health(): Promise<{ tool: string; version: string; status: string }>;
}

export default TestThread;
