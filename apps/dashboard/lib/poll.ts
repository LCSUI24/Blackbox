// Honest demo polling (Req 19.5–19.8, CP-12). Pure: clock, sleep and fetch are injected.

import type { Result, Scenario, TracePoll, Variant } from "@/lib/types";

type PollFetchResult = Result<TracePoll>;

export type FetchTrace = (
  traceId: string,
  opts: { timeoutMs: number },
) => Promise<PollFetchResult>;

export type PollOutcome =
  | { kind: "no_trace_id" }
  | { kind: "ready"; href: string; summary: TracePoll }
  | { kind: "timeout"; latest: TracePoll | null };

/** Runs that must open an incident: every failure, and a double charge on buggy (Req 7.1). */
export function needsIncident(scenario: Scenario, variant: Variant): boolean {
  return scenario === "failure" || (scenario === "double_charge" && variant === "buggy");
}

export function isTraceReady(s: TracePoll, scenario: Scenario, variant: Variant): boolean {
  return (
    s.status !== null &&
    s.completeness === "complete" &&
    (!needsIncident(scenario, variant) || s.incident_id !== null)
  );
}

/**
 * Poll the BFF for a trace until it is Trace_Ready or the deadline passes. The deadline
 * starts at the first poll and includes network time; each request gets the remaining
 * time as its abort timeout (the caller applies `AbortSignal.timeout(timeoutMs)`), and
 * no request starts at or after the deadline.
 */
export async function pollTrace(
  fetchTrace: FetchTrace,
  {
    traceId,
    scenario,
    variant,
    intervalMs = 500,
    deadlineMs = 10_000,
    sleep,
    now,
  }: {
    traceId: string | null;
    scenario: Scenario;
    variant: Variant;
    intervalMs?: number;
    deadlineMs?: number;
    sleep: (ms: number) => Promise<void>;
    now: () => number;
  },
): Promise<PollOutcome> {
  if (traceId === null) return { kind: "no_trace_id" };
  const deadline = now() + deadlineMs;
  let latest: TracePoll | null = null;

  for (;;) {
    const started = now();
    if (started >= deadline) break;
    let r: PollFetchResult | null = null;
    try {
      r = await fetchTrace(traceId, { timeoutMs: deadline - started });
    } catch {
      r = null; // network error or abort: keep polling until the deadline
    }
    if (r?.ok) {
      latest = r.data;
      if (isTraceReady(r.data, scenario, variant)) {
        const href = needsIncident(scenario, variant)
          ? `/incidents/${r.data.incident_id}`
          : `/traces/${traceId}`;
        return { kind: "ready", href, summary: r.data };
      }
    }
    const wait = Math.max(0, started + intervalMs - now());
    if (now() + wait >= deadline) break;
    await sleep(wait);
  }
  return { kind: "timeout", latest };
}
