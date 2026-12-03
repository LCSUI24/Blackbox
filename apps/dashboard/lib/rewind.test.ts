import fc from "fast-check";
import { describe, expect, test } from "vitest";
import {
  clampStep,
  parseStep,
  type RewindEvent,
  snapshotsFromEvents,
  stateAtStep,
  stepForKey,
} from "./rewind";

// Independent reference model of CP-8, written without the helpers under test.

const DIGITS = "0123456789";

/** Decimal integer string (optional sign) after trimming, as BigInt; otherwise null. */
function refInteger(raw: string): bigint | null {
  const s = raw.trim();
  const body = s.startsWith("+") || s.startsWith("-") ? s.slice(1) : s;
  if (body.length === 0 || [...body].some((c) => !DIGITS.includes(c))) return null;
  return BigInt(s.startsWith("-") ? `-${body}` : body);
}

function refParse(raw: unknown, n: number): number | null {
  if (n === 0) return null;
  const i = typeof raw === "string" ? refInteger(raw) : null;
  if (i === null) return n - 1;
  if (i < 0n) return 0;
  if (i > BigInt(n - 1)) return n - 1;
  return Number(i);
}

function refKey(step: number, n: number, key: string): number {
  if (key === "Home") return 0;
  if (key === "End") return n - 1;
  if (key === "ArrowLeft") return step === 0 ? 0 : step - 1;
  if (key === "ArrowRight") return step === n - 1 ? n - 1 : step + 1;
  return step;
}

function isObj(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** Walk back from `step` to the nearest state_snapshot in the same list. */
function refState(events: readonly RewindEvent[], step: number | null) {
  if (step === null) return null;
  for (let i = step; i >= 0; i--) {
    const e = events[i];
    if (e.type !== "state_snapshot") continue;
    const p = isObj(e.safe_payload) ? e.safe_payload : {};
    return {
      step: i,
      event: e,
      pre: isObj(p.pre) ? p.pre : {},
      post: isObj(p.post) ? p.post : {},
    };
  }
  return null;
}

// Generators.

const sideArb = fc.oneof(
  fc.dictionary(fc.string({ maxLength: 6 }), fc.jsonValue({ maxDepth: 2 }), { maxKeys: 4 }),
  fc.constantFrom(null, undefined, 7, "x", [] as unknown[], [1, 2]),
);
const payloadArb = fc.oneof(
  fc.record({ pre: sideArb, post: sideArb }, { requiredKeys: [] }),
  fc.jsonValue({ maxDepth: 2 }),
  fc.constant(undefined),
);
const eventArb: fc.Arbitrary<RewindEvent> = fc.record({
  type: fc.oneof(
    { weight: 3, arbitrary: fc.constant("state_snapshot") },
    { weight: 3, arbitrary: fc.constantFrom("request_start", "request_end", "domain_event", "exception") },
    { weight: 1, arbitrary: fc.string({ maxLength: 16 }) },
  ),
  safe_payload: payloadArb,
});

const stepInputArb = fc.oneof(
  fc.constantFrom(undefined, null, "", " ", "NaN", "Infinity", "-0", "+3", " 2 ", "1.5", "1e2", "0x10"),
  fc.integer({ min: -100, max: 100 }).map(String),
  fc.bigInt({ min: -(10n ** 30n), max: 10n ** 30n }).map(String),
  fc.double().map(String),
  fc.string({ maxLength: 8 }),
  fc.array(fc.string({ maxLength: 3 }), { maxLength: 2 }),
);

const keyArb = fc.constantFrom("ArrowLeft", "ArrowRight", "Home", "End", "Enter", "a", "Tab");

describe("Property 8: CP-8 Rewind State", () => {
  test("prop_state_at_step", () => {
    // **Validates: Requirements 12.3, 12.4, 12.6, 12.10, 12.11, 12.13, 12.14, 22.5**
    fc.assert(
      fc.property(
        fc.array(eventArb, { maxLength: 50 }),
        stepInputArb,
        fc.array(keyArb, { maxLength: 30 }),
        (events, raw, keys) => {
          const n = events.length;
          const snapshots = snapshotsFromEvents(events);

          // Snapshots come only from this list, in Step order, with the event at that Step.
          for (const s of snapshots) {
            expect(s.event).toBe(events[s.step]);
            expect(s.event.type).toBe("state_snapshot");
          }
          expect(snapshots.map((s) => s.step)).toEqual(
            events.flatMap((e, i) => (e.type === "state_snapshot" ? [i] : [])),
          );

          let step = parseStep(raw as string | string[] | null | undefined, n);
          expect(step).toBe(refParse(raw, n));

          const check = () => {
            if (n === 0) {
              expect(step).toBeNull();
              expect(stateAtStep(snapshots, step)).toBeNull();
              return;
            }
            expect(step).not.toBeNull();
            expect(Number.isInteger(step)).toBe(true);
            expect(step as number).toBeGreaterThanOrEqual(0);
            expect(step as number).toBeLessThanOrEqual(n - 1);
            expect(stateAtStep(snapshots, step)).toEqual(refState(events, step));
          };
          check();

          for (const key of keys) {
            const next = stepForKey(step, n, key);
            const handled = ["ArrowLeft", "ArrowRight", "Home", "End"].includes(key);
            if (!handled) {
              expect(next).toBeUndefined();
            } else if (n === 0) {
              expect(next).toBeNull();
            } else {
              expect(next).toBe(refKey(step as number, n, key));
              step = next as number;
            }
            check();
          }
        },
      ),
      { numRuns: 200 },
    );
  });

  test("clampStep matches the reference for any number", () => {
    fc.assert(
      fc.property(fc.double(), fc.integer({ min: 0, max: 50 }), (x, n) => {
        const got = clampStep(x, n);
        if (n === 0) {
          expect(got).toBeNull();
          return;
        }
        const want = Number.isNaN(x)
          ? n - 1
          : x >= n
            ? n - 1
            : x < 1
              ? 0
              : Math.floor(x);
        expect(got).toBe(want);
      }),
      { numRuns: 200 },
    );
  });

  test("examples: empty trace, missing step, no snapshot yet", () => {
    expect(parseStep(undefined, 0)).toBeNull();
    expect(stateAtStep(snapshotsFromEvents([]), null)).toBeNull();
    expect(parseStep(undefined, 3)).toBe(2);
    expect(parseStep("abc", 3)).toBe(2);
    expect(parseStep("-5", 3)).toBe(0);
    expect(parseStep("99", 3)).toBe(2);
    const events: RewindEvent[] = [
      { type: "request_start", safe_payload: {} },
      { type: "state_snapshot", safe_payload: { pre: { balance: 500000 }, post: { balance: 350000 } } },
      { type: "request_end", safe_payload: {} },
    ];
    const snaps = snapshotsFromEvents(events);
    expect(stateAtStep(snaps, 0)).toBeNull();
    expect(stateAtStep(snaps, 2)?.post).toEqual({ balance: 350000 });
  });
});
