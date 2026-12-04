// Rewind temporal correctness (live QA, 2026-12-04): the State pane shows only what was
// recorded at or before the selected step, in either navigation direction.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { TraceExplorer } from "@/components/TraceExplorer";
import type { EventView } from "@/lib/types";

const ev = (n: number, over: Partial<EventView>): EventView => ({
  event_id: `00000000-0000-0000-0000-00000000000${n}`,
  sequence: n,
  type: "request_start",
  operation: "POST /checkout",
  safe_payload: {},
  missing_fields: [],
  parent_event_id: null,
  recorded_at: "2026-12-04T06:46:51Z",
  received_at: "2026-12-04T06:46:51Z",
  ...over,
});

// Real double-charge shape: start, snapshot, VIOLATED result (parent = snapshot), 200 end.
const DOUBLE = [
  ev(1, {}),
  ev(2, {
    type: "state_snapshot",
    operation: "checkout",
    safe_payload: {
      pre: { balance: 500000, order_count: 0 },
      post: { balance: 200000, order_count: 1 },
      input: { amount: 150000 },
    },
  }),
  ev(3, {
    type: "domain_event",
    operation: "invariant_violation",
    parent_event_id: "00000000-0000-0000-0000-000000000002",
    safe_payload: { invariant_id: "checkout_debits_once", result: "VIOLATED", expected: 350000, actual: 200000, missing: [] },
  }),
  ev(4, { type: "request_end", safe_payload: { route: "/checkout", method: "POST", status_code: 200, duration_ms: 9 } }),
];

// Failed checkout: the corruption claim depends on the later HTTP 500 request_end.
const FAILED = [
  ev(1, {}),
  ev(2, {
    type: "state_snapshot",
    operation: "checkout",
    safe_payload: { pre: { balance: 500000, order_count: 0 }, post: { balance: 350000, order_count: 0 } },
  }),
  ev(3, { type: "request_end", safe_payload: { route: "/checkout", method: "POST", status_code: 500, duration_ms: 9 } }),
];

/** The State pane only (the Event pane shows the selected event's own payload). */
function statePane(events: EventView[], step: number): string {
  const html = renderToStaticMarkup(<TraceExplorer events={events} completeness="complete" rawStep={String(step)} />);
  const start = html.indexOf('aria-label="State');
  expect(start).toBeGreaterThan(-1);
  return html.slice(start);
}

const DOUBLE_EXPECT = [
  { snapshot: false, violated: false },
  { snapshot: true, violated: false },
  { snapshot: true, violated: true },
  { snapshot: true, violated: true },
];

describe("rewind shows only state recorded at or before the selected step", () => {
  for (const [dir, order] of [
    ["forward", [0, 1, 2, 3]],
    ["backward", [3, 2, 1, 0]],
  ] as const) {
    it(`double charge, ${dir}`, () => {
      for (const step of order) {
        const pane = statePane(DOUBLE, step);
        const want = DOUBLE_EXPECT[step];
        expect(pane, `step ${step + 1} title`).toContain(`Recorded state at step ${step + 1}`);
        expect(pane.includes("No state captured yet at this step"), `step ${step + 1} empty`).toBe(!want.snapshot);
        expect(/>balance<[^]*200000/.test(pane), `step ${step + 1} snapshot`).toBe(want.snapshot);
        expect(pane.includes("Violated"), `step ${step + 1} violation`).toBe(want.violated);
        expect(pane.includes("checkout_debits_once"), `step ${step + 1} invariant`).toBe(want.violated);
      }
    });

    it(`failed checkout, ${dir}: corruption only once the HTTP 500 is recorded`, () => {
      for (const step of [...order].filter((s) => s < FAILED.length)) {
        const pane = statePane(FAILED, step);
        expect(pane.includes("State corruption"), `step ${step + 1}`).toBe(step === 2);
        expect(/>balance<[^]*350000/.test(pane), `step ${step + 1} snapshot`).toBe(step >= 1);
      }
    });
  }
});
