// Result_Events (business-invariant-engine Req 7.2, 7.4): SDK invariant results recorded as domain events.

import type { EventView } from "@/lib/types";

export type InvariantOutcome = "VIOLATED" | "PASS" | "INSUFFICIENT_EVIDENCE";

export type InvariantResult = {
  eventId: string;
  step: number;
  invariantId: string;
  result: InvariantOutcome;
  expected: number | null;
  actual: number | null;
  difference: number | null;
  /** Step of the parent `state_snapshot`, else null. */
  snapshotStep: number | null;
};

const OPERATIONS = new Set(["invariant_violation", "invariant_check"]);
const RESULTS = new Set<string>(["VIOLATED", "PASS", "INSUFFICIENT_EVIDENCE"]);
const int = (v: unknown): number | null => (Number.isSafeInteger(v) ? (v as number) : null);

/** Well-formed Result_Events in Timeline_Order; malformed payloads are skipped. */
export function invariantResults(events: readonly EventView[]): InvariantResult[] {
  const out: InvariantResult[] = [];
  events.forEach((e, step) => {
    if (e.type !== "domain_event" || !OPERATIONS.has(e.operation)) return;
    const p = e.safe_payload;
    if (typeof p !== "object" || p === null || Array.isArray(p)) return;
    const { invariant_id: id, result } = p;
    if (typeof id !== "string" || typeof result !== "string" || !RESULTS.has(result)) return;
    const expected = int(p.expected);
    const actual = int(p.actual);
    const parent = e.parent_event_id;
    const snap = parent === null ? -1 : events.findIndex((s) => s.type === "state_snapshot" && s.event_id === parent);
    const diff = expected !== null && actual !== null ? actual - expected : null;
    out.push({
      eventId: e.event_id,
      step,
      invariantId: id,
      result: result as InvariantOutcome,
      expected,
      actual,
      difference: diff !== null && Number.isSafeInteger(diff) ? diff : null,
      snapshotStep: snap === -1 ? null : snap,
    });
  });
  return out;
}

/** Results recorded at or before `step` (Req 12.6): a rewound view never shows a later result. */
export function resultsAtStep(results: readonly InvariantResult[], step: number | null): InvariantResult[] {
  return step === null ? [] : results.filter((r) => r.step <= step);
}
