import { vi } from "vitest";

import { ID, describeActionRoute } from "@/test/actionRoute";

const run = (variant: string, outcome: string) => ({
  variant,
  status: "ran",
  exit_code: outcome === "PASS" ? 0 : 1,
  duration_ms: 900,
  test_hash: "a".repeat(64),
  fixture_hash: "b".repeat(64),
  code_sha256: { buggy: "c".repeat(64), fixed: "d".repeat(64) },
  failing_line: null,
  output: "1 passed",
  outcome,
});

describeActionRoute({
  name: "/api/tests/[id]/verify",
  load: async () => {
    vi.resetModules();
    return (await import("@/app/api/tests/[id]/verify/route")).POST;
  },
  bffPath: (id) => `/api/tests/${id}/verify`,
  upstreamPath: (id) => `/tests/${id}/verify`,
  valid: {},
  upstreamBody: {},
  timeoutMs: 95_000,
  upstreamErrors: [
    { status: 404, code: "not_found" },
    { status: 503, code: "replay_disabled" },
    { status: 429, code: "verification_quota" },
    { status: 429, code: "replay_busy" },
  ],
  result: {
    id: "11111111-2222-4333-8444-555555555555",
    test_artifact_id: ID.toLowerCase(),
    test_hash: "a".repeat(64),
    fixture_hash: "b".repeat(64),
    verdict: "VERIFIED",
    scope: "applies only to this test, fixture and bundled code versions",
    buggy: run("buggy", "FAIL_EXPECTED"),
    fixed: run("fixed", "PASS"),
    started_at: "2026-12-01T10:00:00Z",
    finished_at: "2026-12-01T10:00:02Z",
  },
});
