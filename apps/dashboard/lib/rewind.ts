// Step selection and State_At_Step (Req 12.3, 12.4, 12.6, 12.10, 12.11, 12.13, 12.14, CP-8).
// A Step is a zero-based index into the events list in Timeline_Order; `null` means no Step (n = 0).

/** Structural subset of an events-response row; any wider event type fits. */
export type RewindEvent = { type: string; safe_payload: unknown };

export type Snapshot<E extends RewindEvent = RewindEvent> = {
  step: number;
  event: E;
  pre: Record<string, unknown>;
  post: Record<string, unknown>;
};

function side(payload: unknown, key: "pre" | "post"): Record<string, unknown> {
  if (typeof payload !== "object" || payload === null || Array.isArray(payload)) return {};
  const v = (payload as Record<string, unknown>)[key];
  return typeof v === "object" && v !== null && !Array.isArray(v)
    ? (v as Record<string, unknown>)
    : {};
}

/** The `state_snapshot` events of the same list, with their Step; non-object pre/post become {} (Req 8.2). */
export function snapshotsFromEvents<E extends RewindEvent>(events: readonly E[]): Snapshot<E>[] {
  const out: Snapshot<E>[] = [];
  events.forEach((event, step) => {
    if (event.type === "state_snapshot") {
      out.push({
        step,
        event,
        pre: side(event.safe_payload, "pre"),
        post: side(event.safe_payload, "post"),
      });
    }
  });
  return out;
}

/** Clamp to 0..n-1; `null` when n = 0. NaN selects the last Step; fractions truncate. */
export function clampStep(step: number, n: number): number | null {
  if (n <= 0) return null;
  if (Number.isNaN(step)) return n - 1;
  return Math.min(n - 1, Math.max(0, Math.trunc(step)));
}

/** URL `step` value: missing or not an integer → last Step; integers are clamped (Req 12.14). */
export function parseStep(raw: string | string[] | null | undefined, n: number): number | null {
  if (n <= 0) return null;
  if (typeof raw !== "string" || !/^[+-]?\d+$/.test(raw.trim())) return n - 1;
  return clampStep(Number(raw.trim()), n);
}

/**
 * Each event's delta in whole ms from the first event's `recorded_at` (Req 5.2); `null` where
 * either timestamp is unparsable. Uses only recorded timestamps, never wall-clock time.
 */
export function offsetsMs(events: readonly { recorded_at: string }[]): (number | null)[] {
  const t0 = events.length ? Date.parse(events[0].recorded_at) : Number.NaN;
  return events.map((e) => {
    const d = Date.parse(e.recorded_at) - t0;
    return Number.isNaN(d) ? null : Math.round(d);
  });
}

/** 9 → "+9 ms", -3 → "−3 ms", null → "—". */
export function formatOffset(ms: number | null): string {
  if (ms === null) return "—";
  return `${ms < 0 ? "−" : "+"}${Math.abs(ms).toLocaleString("en-US")} ms`;
}

const REWIND_KEYS = new Set(["ArrowLeft", "ArrowRight", "Home", "End"]);

/**
 * Next Step for a rewind key (Req 12.4): ArrowLeft, ArrowRight, Home, End.
 * Returns `undefined` for any other key so the caller knows not to preventDefault.
 */
export function stepForKey(step: number | null, n: number, key: string): number | null | undefined {
  if (n <= 0) return REWIND_KEYS.has(key) ? null : undefined;
  const current = step === null ? n - 1 : (clampStep(step, n) as number);
  switch (key) {
    case "ArrowLeft":
      return clampStep(current - 1, n);
    case "ArrowRight":
      return clampStep(current + 1, n);
    case "Home":
      return 0;
    case "End":
      return n - 1;
    default:
      return undefined;
  }
}

/** The Snapshot with the greatest Step ≤ `step`, or null (Req 12.6). Snapshots must be in Step order. */
export function stateAtStep<E extends RewindEvent>(
  snapshots: readonly Snapshot<E>[],
  step: number | null,
): Snapshot<E> | null {
  if (step === null) return null;
  let found: Snapshot<E> | null = null;
  for (const s of snapshots) {
    if (s.step > step) break;
    found = s;
  }
  return found;
}
