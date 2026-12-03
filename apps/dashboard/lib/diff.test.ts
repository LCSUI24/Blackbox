import fc from "fast-check";
import { expect, test } from "vitest";

import { fieldDiff } from "./diff";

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
