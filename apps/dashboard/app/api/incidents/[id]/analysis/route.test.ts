import { vi } from "vitest";

import { ID, describeActionRoute } from "@/test/actionRoute";

describeActionRoute({
  name: "/api/incidents/[id]/analysis",
  load: async () => {
    vi.resetModules();
    return (await import("@/app/api/incidents/[id]/analysis/route")).POST;
  },
  bffPath: (id) => `/api/incidents/${id}/analysis`,
  upstreamPath: (id) => `/incidents/${id}/analysis`,
  valid: {},
  upstreamBody: {},
  timeoutMs: 25_000,
  upstreamErrors: [
    { status: 404, code: "not_found" },
    { status: 422, code: "validation_error" },
  ],
  result: {
    id: "11111111-2222-4333-8444-555555555555",
    incident_id: ID.toLowerCase(),
    root_cause: "Hypothesis: non-atomic debit.",
    evidence_event_ids: [],
    confidence: "low",
    missing_context: [],
    suggested_fix: "",
    source: "rules",
    llm_attempted: false,
    created_at: "2026-12-01T10:00:00Z",
  },
});
