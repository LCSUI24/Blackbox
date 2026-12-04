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

const isInt = (v: unknown): v is number => Number.isSafeInteger(v);

/**
 * Balance went down while `order_count` stayed equal, both safe integers on both sides of one
 * recorded snapshot (Req 5.3; business-invariant-engine 7.8). Otherwise null.
 */
export function detectCorruption(
  pre: Record<string, unknown>,
  post: Record<string, unknown>,
): Corruption | null {
  const a = pre.balance;
  const b = post.balance;
  if (!isInt(a) || !isInt(b) || b >= a) return null;
  if (!isInt(pre.order_count) || pre.order_count !== post.order_count) return null;
  return { pre: a, post: b, difference: a - b };
}

type TraceEvent = { type: string; operation: string; safe_payload: unknown };

/**
 * The trace supports the failed-checkout reading (7.8): complete, exactly one `checkout`
 * snapshot, and a last `request_end` with an integer status ≥ 500.
 */
export function failedCheckoutEvidence(events: readonly TraceEvent[], completeness: string): boolean {
  if (completeness !== "complete") return false;
  if (events.filter((e) => e.type === "state_snapshot" && e.operation === "checkout").length !== 1) return false;
  const end = events.findLast((e) => e.type === "request_end")?.safe_payload;
  const status = isObject(end) ? end.status_code : undefined;
  return isInt(status) && status >= 500;
}
