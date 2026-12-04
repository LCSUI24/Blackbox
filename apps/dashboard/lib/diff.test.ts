import fc from "fast-check";
import { expect, test } from "vitest";

import { detectCorruption, failedCheckoutEvidence, fieldDiff } from "./diff";

type Obj = Record<string, unknown>;

// Reference model: JSON equality via canonical serialization (keys sorted at every depth).
function canonical(v: unknown): string {
  if (Array.isArray(v)) return `[${v.map(canonical).join(",")}]`;
  if (typeof v === "object" && v !== null) {
    const keys = Object.keys(v).sort();
    return `{${keys.map((k) => `${JSON.stringify(k)}:${canonical((v as Obj)[k])}`).join(",")}}`;
  }
  return JSON.stringify(v);
}

// Same JSON value with object keys reversed at every depth, to exercise key-order independence.
function reorder(v: unknown): unknown {
  if (Array.isArray(v)) return v.map(reorder);
  if (typeof v === "object" && v !== null) {
    const out: Obj = {};
    for (const k of Object.keys(v).reverse()) {
      Object.defineProperty(out, k, {
        value: reorder((v as Obj)[k]),
        enumerable: true,
        writable: true,
        configurable: true,
      });
    }
    return out;
  }
  return v;
}

const keyArb = fc.oneof(fc.constantFrom("balance", "order_count", "a", "b", "__proto__"), fc.string());
const objArb = fc.dictionary(keyArb, fc.jsonValue(), { maxKeys: 8 });

// Independent pairs, plus pairs where post shares (reordered) values with pre so "unchanged" is common.
const pairArb = fc.oneof(
  fc.tuple(objArb, objArb),
  fc.tuple(objArb, objArb, fc.func(fc.boolean())).map(([pre, extra, keep]): [Obj, Obj] => {
    const post = reorder(extra) as Obj;
    for (const k of Object.keys(pre)) {
      if (keep(k)) Object.defineProperty(post, k, { value: reorder(pre[k]), enumerable: true, writable: true, configurable: true });
    }
    return [pre, post];
  }),
);

test("prop_field_diff (Property 7: CP-7 Field Diff Correctness)", () => {
  fc.assert(
    fc.property(pairArb, ([pre, post]) => {
      const diffs = fieldDiff(pre, post);
      const fields = diffs.map((d) => d.field);
      const union = new Set([...Object.keys(pre), ...Object.keys(post)]);

      // Exactly the union of keys, once each, in code-unit order.
      expect(new Set(fields).size).toBe(fields.length);
      expect(new Set(fields)).toEqual(union);
      for (let i = 1; i < fields.length; i++) expect(fields[i - 1] < fields[i]).toBe(true);

      for (const d of diffs) {
        const inPre = Object.hasOwn(pre, d.field);
        const inPost = Object.hasOwn(post, d.field);
        const expected = !inPre
          ? "added"
          : !inPost
            ? "removed"
            : canonical(pre[d.field]) === canonical(post[d.field])
              ? "unchanged"
              : "changed";
        expect(d.change).toBe(expected);
        if (inPre) expect(d.pre).toBe(pre[d.field]);
        if (inPost) expect(d.post).toBe(post[d.field]);
      }
    }),
    { numRuns: 200 },
  );
});

// Feature: visual-redesign, Property 5: State-corruption detection is exact.
const balanceArb = fc.oneof(
  fc.integer({ min: -1_000_000, max: 1_000_000 }),
  fc.double(),
  fc.constantFrom("500000", null, true, [500000]),
);
const countArb = fc.oneof(fc.nat({ max: 3 }), fc.constantFrom("0", null, [0], { n: 0 }));
const sideArb = fc.record({ balance: balanceArb, order_count: countArb }, { requiredKeys: [] });
// Half the pairs give post the same order_count as pre (or the same absence).
const corruptionPairArb = fc.tuple(sideArb, sideArb, fc.boolean()).map(([pre, post, same]): [Obj, Obj] => {
  if (!same) return [pre, post];
  const out: Obj = { ...post };
  delete out.order_count;
  if (Object.hasOwn(pre, "order_count")) out.order_count = reorder(pre.order_count);
  return [pre, out];
});

test("Feature: visual-redesign, Property 5: detectCorruption is exact", () => {
  // **Validates: Requirements 5.3** (business-invariant-engine 7.8: integers on both sides, order_count required)
  const int = (v: unknown): v is number => Number.isSafeInteger(v);
  fc.assert(
    fc.property(corruptionPairArb, ([pre, post]) => {
      const sameCount =
        int(pre.order_count) && int(post.order_count) && canonical(pre.order_count) === canonical(post.order_count);
      const a = pre.balance;
      const b = post.balance;
      const want = int(a) && int(b) && b < a && sameCount;
      const got = detectCorruption(pre, post);
      expect(got !== null).toBe(want);
      if (got) expect(got).toEqual({ pre: a, post: b, difference: (a as number) - (b as number) });
    }),
    { numRuns: 100 },
  );
});

test("detectCorruption examples from the checkout scenario", () => {
  expect(detectCorruption({ balance: 500000, order_count: 0 }, { balance: 350000, order_count: 0 })).toEqual({
    pre: 500000,
    post: 350000,
    difference: 150000,
  });
  // Success (an order was created) and the fixed variant (balance kept) are not corruption.
  expect(detectCorruption({ balance: 500000, order_count: 0 }, { balance: 350000, order_count: 1 })).toBeNull();
  expect(detectCorruption({ balance: 500000, order_count: 0 }, { balance: 500000, order_count: 0 })).toBeNull();
  expect(detectCorruption({}, {})).toBeNull();
  // Absent order_count is no longer corruption (7.8).
  expect(detectCorruption({ balance: 500000 }, { balance: 350000 })).toBeNull();
});

test("failedCheckoutEvidence needs a complete trace, one checkout snapshot and a 5xx end", () => {
  const ev = (type: string, operation: string, safe_payload: unknown = {}) => ({ type, operation, safe_payload });
  const snap = ev("state_snapshot", "checkout", { pre: { balance: 500000, order_count: 0 } });
  const buggy = [ev("request_start", "POST /checkout"), snap, ev("request_end", "POST /checkout", { status_code: 500 })];
  expect(failedCheckoutEvidence(buggy, "complete")).toBe(true);
  expect(failedCheckoutEvidence(buggy, "incomplete")).toBe(false);
  expect(failedCheckoutEvidence([buggy[0], buggy[2]], "complete")).toBe(false);
  expect(failedCheckoutEvidence([buggy[0], snap, snap, buggy[2]], "complete")).toBe(false);
  expect(failedCheckoutEvidence([buggy[0], snap, ev("request_end", "x", { status_code: 200 })], "complete")).toBe(false);
  // A snapshot missing order_count passes the gate, but detectCorruption gives no callout.
  expect(detectCorruption({ balance: 500000 }, { balance: 350000 })).toBeNull();
});
