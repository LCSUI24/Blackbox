// Field_Diff (Req 8.1, 12.6, CP-7). The dashboard is the only diff implementation.

export type FieldChange = "unchanged" | "changed" | "added" | "removed";
export type FieldDiff = {
  field: string;
  pre?: unknown;
  post?: unknown;
  change: FieldChange;
};

function isObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** JSON value equality; object key order is ignored, array order is not. */
export function jsonEqual(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    return a.every((v, i) => jsonEqual(v, b[i]));
  }
  if (isObject(a) && isObject(b)) {
    const ka = Object.keys(a);
    if (ka.length !== Object.keys(b).length) return false;
    return ka.every((k) => Object.hasOwn(b, k) && jsonEqual(a[k], b[k]));
  }
  return false;
}

/** One entry per key in the union of `pre` and `post`, sorted by field name. */
export function fieldDiff(
  pre: Record<string, unknown>,
  post: Record<string, unknown>,
): FieldDiff[] {
  // Code-unit order, not localeCompare, so the order never depends on the browser locale.
  const fields = [...new Set([...Object.keys(pre), ...Object.keys(post)])].sort();
  return fields.map((field): FieldDiff => {
    const inPre = Object.hasOwn(pre, field);
    const inPost = Object.hasOwn(post, field);
    if (!inPre) return { field, post: post[field], change: "added" };
    if (!inPost) return { field, pre: pre[field], change: "removed" };
    const change = jsonEqual(pre[field], post[field]) ? "unchanged" : "changed";
    return { field, pre: pre[field], post: post[field], change };
  });
}

export type Corruption = { pre: number; post: number; difference: number };

const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/**
 * Balance went down while `order_count` did not change (equal, or absent on both sides), from
 * one recorded snapshot only (Req 5.3). Otherwise null.
 */
export function detectCorruption(
  pre: Record<string, unknown>,
  post: Record<string, unknown>,
): Corruption | null {
  const a = pre.balance;
  const b = post.balance;
  if (!isNum(a) || !isNum(b) || b >= a) return null;
  const inPre = Object.hasOwn(pre, "order_count");
  if (inPre !== Object.hasOwn(post, "order_count")) return null;
  if (inPre && !jsonEqual(pre.order_count, post.order_count)) return null;
  return { pre: a, post: b, difference: a - b };
}
