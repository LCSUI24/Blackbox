import fc from "fast-check";
import { describe, expect, it } from "vitest";
import { consequence, outcome } from "@/components/DemoPanel";
import type { TriggerResult } from "@/lib/types";

const result = fc.record<TriggerResult>({
  trace_id: fc.option(fc.uuid(), { nil: null }),
  http_status: fc.integer({ min: 100, max: 599 }),
  balance_before: fc.integer({ min: 0, max: 1_000_000 }),
  balance_after: fc.integer({ min: 0, max: 1_000_000 }),
  order_count: fc.integer({ min: 0, max: 3 }),
  session_user_id: fc.uuid(),
});

describe("consequence", () => {
  // Feature: visual-redesign, Property 7: Failed-checkout consequence only from real data
  // **Validates: Requirements 8.3**
  it("returns a charge iff 5xx, lower balance and no order", () => {
    fc.assert(
      fc.property(result, (r) => {
        const failed = r.http_status >= 500 && r.balance_after < r.balance_before && r.order_count === 0;
        const c = consequence(r);
        expect(c !== null).toBe(failed);
        if (c) expect(c.charged).toBe(r.balance_before - r.balance_after);
      }),
      { numRuns: 100 },
    );
  });

  it("buggy failed checkout charges Rp 150,000", () => {
    const r = {
      trace_id: null,
      http_status: 500,
      balance_before: 500_000,
      balance_after: 350_000,
      order_count: 0,
      session_user_id: "00000000-0000-0000-0000-000000000001",
    };
    expect(consequence(r)).toEqual({ charged: 150_000 });
    expect(consequence({ ...r, balance_after: 500_000 })).toBeNull();
  });
});
describe("outcome", () => {
  // **Validates: Requirements 8.2**
  it("success only below 500 with an order, failure at 500 or above", () => {
    const r = {
      trace_id: null,
      http_status: 200,
      balance_before: 500_000,
      balance_after: 350_000,
      order_count: 1,
      session_user_id: "00000000-0000-0000-0000-000000000001",
    };
    expect(outcome(r)).toBe("success");
    expect(outcome({ ...r, order_count: 0 })).toBeNull();
    expect(outcome({ ...r, http_status: 499 })).toBe("success");
    expect(outcome({ ...r, http_status: 500, order_count: 0 })).toBe("failure");
    expect(outcome({ ...r, http_status: 503 })).toBe("failure"); // 5xx never shows success
  });
});
