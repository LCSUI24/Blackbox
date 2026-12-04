import { describe, expect, it } from "vitest";
import { invariantResults, resultsAtStep } from "./invariants";
import type { EventView } from "./types";

let n = 0;
const ev = (over: Partial<EventView>): EventView => ({
  event_id: `e${++n}`,
  sequence: n,
  type: "domain_event",
  operation: "invariant_violation",
  safe_payload: {},
  missing_fields: [],
  parent_event_id: null,
  recorded_at: "2026-12-01T10:00:00Z",
  received_at: "2026-12-01T10:00:00Z",
  ...over,
});

describe("invariantResults", () => {
  it("reads well-formed results with the parent snapshot step and skips malformed payloads", () => {
    const snap = ev({ type: "state_snapshot", operation: "checkout" });
    const events = [
      ev({ type: "request_start", operation: "POST /checkout" }),
      snap,
      ev({
        parent_event_id: snap.event_id,
        safe_payload: { invariant_id: "checkout_debits_once", result: "VIOLATED", expected: 350000, actual: 200000 },
      }),
      ev({ operation: "invariant_check", safe_payload: { invariant_id: "x", result: "PASS", expected: 1, actual: 1 } }),
      ev({ safe_payload: { invariant_id: "x", result: "MAYBE" } }),
      ev({ safe_payload: { result: "PASS" } }),
      ev({ operation: "checkout", safe_payload: { invariant_id: "x", result: "PASS" } }),
      ev({ type: "state_snapshot", safe_payload: { invariant_id: "x", result: "PASS" } }),
    ];
    const r = invariantResults(events);
    expect(r).toHaveLength(2);
    expect(r[0]).toMatchObject({ step: 2, result: "VIOLATED", expected: 350000, actual: 200000, difference: -150000 });
    expect(r[0].snapshotStep).toBe(1);
    expect(r[1]).toMatchObject({ result: "PASS", difference: 0, snapshotStep: null });
  });

  it("treats non-safe integers as missing", () => {
    const [r] = invariantResults([
      ev({ safe_payload: { invariant_id: "x", result: "VIOLATED", expected: 2 ** 60, actual: "5", extra: 1.5 } }),
    ]);
    expect(r).toMatchObject({ expected: null, actual: null, difference: null });
  });
});

describe("resultsAtStep", () => {
  it("keeps only results at or before the step, in both directions", () => {
    const r = invariantResults([
      ev({ type: "request_start", operation: "POST" }),
      ev({ safe_payload: { invariant_id: "a", result: "VIOLATED", expected: 1, actual: 2 } }),
      ev({ operation: "invariant_check", safe_payload: { invariant_id: "b", result: "PASS", expected: 1, actual: 1 } }),
    ]);
    const ids = (step: number | null) => resultsAtStep(r, step).map((x) => x.invariantId);
    for (const order of [[0, 1, 2], [2, 1, 0]]) {
      expect(order.map(ids)).toEqual(order.map((s) => [[], ["a"], ["a", "b"]][s]));
    }
    expect(ids(null)).toEqual([]);
  });
});
