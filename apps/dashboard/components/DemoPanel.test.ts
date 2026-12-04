import fc from "fast-check";
import { describe, expect, it } from "vitest";
import { SCENARIO, consequence, outcome, overcharge, overchargeText } from "@/components/DemoPanel";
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
describe("overcharge", () => {
  // Feature: business-invariant-engine, overcharge only from the response
  // **Validates: Requirements 7.7**
  it("returns the extra iff status < 500, an order and charged > price", () => {
    fc.assert(
      fc.property(result, fc.integer({ min: 0, max: 1_000_000 }), (r, price) => {
        const charged = r.balance_before - r.balance_after;
        const o = overcharge(r, price);
        expect(o !== null).toBe(r.http_status < 500 && r.order_count > 0 && charged > price);
        if (o) expect(o).toEqual({ charged, extra: charged - price });
      }),
      { numRuns: 100 },
    );
  });

  it("buggy double charge: 500000 → 200000 is Rp 150,000 more than the price", () => {
    const r = {
      trace_id: null,
      http_status: 200,
      balance_before: 500_000,
      balance_after: 200_000,
      order_count: 1,
      session_user_id: "00000000-0000-0000-0000-000000000001",
    };
    const o = overcharge(r, SCENARIO.price);
    expect(o).toEqual({ charged: 300_000, extra: 150_000 });
    expect(overchargeText(r, { charged: 300_000, extra: 150_000 })).toBe(
      "HTTP 200 · order created · charged Rp 300,000 — Rp 150,000 more than the price",
    );
    expect(overcharge({ ...r, balance_after: 350_000 }, SCENARIO.price)).toBeNull();
    expect(outcome(r)).toBe("success");
    expect(consequence(r)).toBeNull();
  });
});
