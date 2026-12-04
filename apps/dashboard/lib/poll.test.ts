import fc from "fast-check";
import { describe, expect, it, test } from "vitest";
import { type FetchTrace, needsIncident, pollTrace } from "./poll";
import type { Result, Scenario, TracePoll, Variant } from "./types";

// Independent reference for Trace_Ready (glossary), written without isTraceReady.
const INCIDENT_RUNS = ["failure/buggy", "failure/fixed", "double_charge/buggy"];
function refReady(s: TracePoll, scenario: Scenario, variant: Variant): boolean {
  if (s.status === null || s.completeness !== "complete") return false;
  return INCIDENT_RUNS.includes(`${scenario}/${variant}`) ? s.incident_id !== null : true;
}

describe("needsIncident", () => {
  it.each([
    ["success", "buggy", false],
    ["success", "fixed", false],
    ["failure", "buggy", true],
    ["failure", "fixed", true],
    ["double_charge", "buggy", true],
    ["double_charge", "fixed", false],
  ] as const)("%s on %s → %s", (scenario, variant, want) => {
    expect(needsIncident(scenario, variant)).toBe(want);
  });
});

type Reply =
  | { kind: "data"; data: TracePoll } // partial, complete, incident-on-incomplete, ready
  | { kind: "error"; status: number } // not found (404), upstream error (502)
  | { kind: "throw" }; // network error

const uuidArb = fc.uuid().map((u) => u.toLowerCase());
const summaryArb: fc.Arbitrary<TracePoll> = fc.record({
  id: uuidArb,
  status: fc.constantFrom(null, 200, 500),
  completeness: fc.constantFrom("complete" as const, "incomplete" as const),
  anomalies: fc.subarray(["missing_start", "missing_end", "sequence_gap"]),
  incident_id: fc.option(uuidArb, { nil: null }),
});
const replyArb: fc.Arbitrary<Reply> = fc.oneof(
  { weight: 4, arbitrary: summaryArb.map((data) => ({ kind: "data" as const, data })) },
  { weight: 2, arbitrary: fc.constantFrom(404, 502).map((status) => ({ kind: "error" as const, status })) },
  { weight: 1, arbitrary: fc.constant({ kind: "throw" as const }) },
);

describe("Property 12: CP-12 Honest Demo Result", () => {
  test("prop_poll_honest", async () => {
    // **Validates: Requirements 3.3, 19.5, 19.6, 19.7, 19.8**
    await fc.assert(
      fc.asyncProperty(
        fc.constantFrom<Scenario>("success", "failure", "double_charge"),
        fc.constantFrom<Variant>("buggy", "fixed"),
        fc.option(uuidArb, { nil: null }),
        fc.array(replyArb, { minLength: 1, maxLength: 30 }),
        // Latencies up to 4 s: many exceed the remaining budget and get aborted.
        fc.array(fc.integer({ min: 0, max: 4_000 }), { minLength: 1, maxLength: 30 }),
        fc.option(fc.integer({ min: 50, max: 1_500 }), { nil: undefined }),
        fc.option(fc.integer({ min: 0, max: 5_000 }), { nil: undefined }),
        fc.integer({ min: 0, max: 1_000_000 }),
        async (scenario, variant, traceId, replies, latencies, intervalArg, deadlineArg, t0) => {
          const intervalMs = intervalArg ?? 500;
          const deadlineMs = deadlineArg ?? 10_000;
          let t = t0;
          const deadline = t0 + deadlineMs;
          const calls: { start: number; end: number; timeoutMs: number; delivered: TracePoll | null }[] = [];

          const fetchTrace: FetchTrace = async (id, { timeoutMs }) => {
            expect(id).toBe(traceId);
            const i = calls.length;
            const reply = replies[i % replies.length];
            const latency = latencies[i % latencies.length];
            const call = { start: t, end: t, timeoutMs, delivered: null as TracePoll | null };
            calls.push(call);
            if (latency >= timeoutMs) {
              t += timeoutMs; // AbortSignal.timeout fires: nothing is delivered
              call.end = t;
              throw new DOMException("timed out", "TimeoutError");
            }
            t += latency;
            call.end = t;
            if (reply.kind === "throw") throw new TypeError("fetch failed");
            if (reply.kind === "error") {
              const r: Result<TracePoll> = {
                ok: false,
                status: reply.status,
                error: { code: reply.status === 404 ? "not_found" : "upstream_unavailable", message: "x", details: [] },
              };
              return r;
            }
            call.delivered = reply.data;
            return { ok: true, data: reply.data };
          };
          const sleep = async (ms: number) => {
            expect(ms).toBeGreaterThanOrEqual(0);
            t += ms;
          };

          const out = await pollTrace(fetchTrace, {
            traceId,
            scenario,
            variant,
            intervalMs: intervalArg,
            deadlineMs: deadlineArg,
            sleep,
            now: () => t,
          });

          // 19.8: no poll for a null trace id.
          if (traceId === null) {
            expect(out).toEqual({ kind: "no_trace_id" });
            expect(calls).toHaveLength(0);
            return;
          }

          // 19.5: every start before the deadline, timeout = remaining budget, ≥ interval apart.
          calls.forEach((c, i) => {
            expect(c.start).toBeLessThan(deadline);
            expect(c.timeoutMs).toBeGreaterThan(0);
            expect(c.timeoutMs).toBeLessThanOrEqual(deadline - c.start);
            if (i > 0) expect(c.start - calls[i - 1].start).toBeGreaterThanOrEqual(intervalMs);
          });

          const delivered = calls.flatMap((c) => (c.delivered ? [c.delivered] : []));
          const firstReady = calls.findIndex((c) => c.delivered !== null && refReady(c.delivered, scenario, variant));

          if (firstReady >= 0) {
            // 19.6: navigate on the first Trace_Ready summary, and stop polling there.
            const s = calls[firstReady].delivered as TracePoll;
            expect(calls).toHaveLength(firstReady + 1);
            expect(out).toEqual({
              kind: "ready",
              href: INCIDENT_RUNS.includes(`${scenario}/${variant}`) ? `/incidents/${s.incident_id}` : `/traces/${traceId}`,
              summary: s,
            });
            return;
          }

          // 19.7: no Trace_Ready summary → timeout with only the last summary actually received.
          expect(out.kind).toBe("timeout");
          if (out.kind !== "timeout") return;
          expect(out.latest).toBe(delivered.length ? delivered[delivered.length - 1] : null);
          // It gave up only because the next request could not start before the deadline.
          if (deadlineMs > 0) expect(calls.length).toBeGreaterThan(0);
          const last = calls[calls.length - 1];
          if (last) expect(Math.max(last.end, last.start + intervalMs)).toBeGreaterThanOrEqual(deadline);
        },
      ),
      { numRuns: 200 },
    );
  });

  test("examples: incident on an incomplete trace never navigates; ready navigates", async () => {
    let t = 0;
    const id = "00000000-0000-0000-0000-0000000000aa";
    const inc = "00000000-0000-0000-0000-0000000000bb";
    const partial: TracePoll = { id, status: 500, completeness: "incomplete", anomalies: ["missing_end"], incident_id: inc };
    const ready: TracePoll = { ...partial, completeness: "complete", anomalies: [] };
    const opts = { traceId: id, scenario: "failure" as const, variant: "buggy" as const, sleep: async (ms: number) => void (t += ms), now: () => t };

    const stuck = await pollTrace(async () => ({ ok: true, data: partial }), opts);
    expect(stuck).toEqual({ kind: "timeout", latest: partial });

    t = 0;
    const seq = [partial, ready];
    let n = 0;
    const ok = await pollTrace(async () => ({ ok: true, data: seq[n++] }), opts);
    expect(ok).toEqual({ kind: "ready", href: `/incidents/${inc}`, summary: ready });
    expect(n).toBe(2);
  });
});
