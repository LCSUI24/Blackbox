// Mirrors services/api/api/schemas/reads.py and examples/checkout-demo/demo.py.
// UUIDs are lowercase strings; datetimes are UTC ISO-8601 strings.

export type Trigger = "exception" | "http_5xx" | "invariant_violation";
export type Completeness = "complete" | "incomplete";

export type Page<T> = { items: T[]; next_cursor: string | null };

export type TraceSummary = {
  id: string;
  started_at: string | null;
  ended_at: string | null;
  last_received_at: string;
  status: number | null;
  completeness: Completeness;
  anomalies: string[];
  out_of_order_count: number;
  event_count: number;
  incident_id: string | null;
  method: string | null;
  route: string | null;
  status_code: number | null;
  duration_ms: number | null;
};

export type IncidentItem = {
  id: string;
  trace_id: string;
  status: "OPEN";
  trigger: Trigger;
  invariant_id: string | null;
  opened_at: string;
  last_seen_at: string;
  method: string | null;
  route: string | null;
  status_code: number | null;
  completeness: Completeness;
};

export type IncidentDetail = IncidentItem & { trace: TraceSummary };

export type EventView = {
  event_id: string;
  sequence: number;
  type: string;
  operation: string;
  safe_payload: Record<string, unknown>;
  missing_fields: string[];
  parent_event_id: string | null;
  recorded_at: string;
  received_at: string;
};

export type EventsResponse = { items: EventView[]; truncated: boolean };

export type SnapshotView = {
  event_id: string;
  sequence: number;
  operation: string;
  pre: Record<string, unknown>;
  post: Record<string, unknown>;
  missing_fields: string[];
};

export type StateResponse = { items: SnapshotView[]; truncated: boolean };

export type IncidentCounts = {
  exception: number;
  http_5xx: number;
  invariant_violation: number;
};

export type ProjectInfo = { name: string; is_demo: boolean };

export type Overview = {
  project: ProjectInfo;
  traces_total: number;
  incidents_total: number;
  events_total: number;
  traces_24h: number;
  incidents_24h: number;
  events_24h: number;
  incomplete_traces: number;
  incidents_by_trigger: IncidentCounts;
  latest_event_at: string | null;
};

// GET /api/v1/overview/activity (visual-redesign design.md)
export type Range = "24h" | "7d";
export type Point = { t: string; count: number };
export type LatencyPoint = {
  t: string;
  p50: number | null;
  p95: number | null;
  count: number;
};
export type StatusClassCounts = {
  "1xx": number;
  "2xx": number;
  "3xx": number;
  "4xx": number;
  "5xx": number;
  none: number;
};
export type VerdictCounts = Record<Verdict, number>;
export type Activity = {
  range: Range;
  bucket_seconds: number;
  start: string;
  end: string;
  requests: Point[];
  incidents: Point[];
  traces_total: number;
  incidents_total: number;
  traces_with_incident: number;
  status_classes: StatusClassCounts;
  latency: LatencyPoint[];
  latency_overall: LatencyPoint;
  verdicts: VerdictCounts;
};

// Demo_Service (examples/checkout-demo/demo.py)
export type Scenario = "success" | "failure" | "double_charge";
export type Variant = "buggy" | "fixed";
export type DemoTrigger = { scenario: Scenario; variant: Variant };
export type DemoReset = { session_user_id: string };

export type TriggerResult = {
  trace_id: string | null;
  http_status: number;
  balance_before: number;
  balance_after: number;
  order_count: number;
  session_user_id: string;
};

// Body of the BFF poll route GET /api/traces/{id}.
export type TracePoll = Pick<
  TraceSummary,
  "id" | "status" | "completeness" | "anomalies" | "incident_id"
>;

// Investigation API (services/api/api/schemas/investigation.py).
export type SupportedInvariant = "failed_checkout_keeps_balance" | "checkout_debits_once";
export type Analysis = {
  id: string;
  incident_id: string;
  root_cause: string;
  evidence_event_ids: string[];
  confidence: "low" | "medium" | "high";
  missing_context: string[];
  suggested_fix: string;
  source: "llm" | "rules";
  llm_attempted: boolean;
  created_at: string;
};

export type TestArtifact = {
  id: string;
  incident_id: string;
  adapter: "checkout_v1";
  invariant_id: SupportedInvariant;
  invariant_text: string;
  fixture: Record<string, number>;
  code: string;
  test_hash: string;
  fixture_hash: string;
  created_at: string;
};

export type Outcome = "FAIL_EXPECTED" | "PASS" | "INCONCLUSIVE";
export type Verdict = "VERIFIED" | "NOT_VERIFIED" | "INCONCLUSIVE";

export type Run = {
  variant: string | null;
  status: string;
  exit_code: number | null;
  duration_ms: number | null;
  test_hash: string | null;
  fixture_hash: string | null;
  code_sha256: Record<string, string> | null;
  failing_line: string | null;
  output: string;
  outcome: Outcome;
};

export type Verification = {
  id: string;
  test_artifact_id: string;
  test_hash: string;
  fixture_hash: string;
  verdict: Verdict;
  scope: string;
  buggy: Run;
  fixed: Run;
  started_at: string;
  finished_at: string;
};

export type Investigation = {
  analysis: Analysis | null;
  test: TestArtifact | null;
  verification: Verification | null;
  replay_enabled: boolean;
  supported_invariant: SupportedInvariant | null;
};

export type GenerateTest = { invariant_id: string; approved: boolean };

export type ErrorDetail = {
  event_index: number | null;
  field: string | null;
  reason: string;
};

export type ErrorBody = {
  error: { code: string; message: string; details: ErrorDetail[] };
};

export type Result<T> =
  | { ok: true; data: T }
  | { ok: false; status: number; error: ErrorBody["error"] };

export type FieldChange = "unchanged" | "changed" | "added" | "removed";
export type FieldDiff = {
  field: string;
  pre?: unknown;
  post?: unknown;
  change: FieldChange;
};
