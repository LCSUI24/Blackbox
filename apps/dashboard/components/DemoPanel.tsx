"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Clock, Play, RotateCw, Trash2 } from "lucide-react";
import { ErrorState } from "@/components/ErrorState";
import { StatusBadge } from "@/components/StatusBadge";
import { getTrace, resetDemo, triggerDemo } from "@/lib/bff";
import { formatRupiah } from "@/lib/format";
import { pollTrace, type PollOutcome } from "@/lib/poll";
import type { DemoTrigger, ErrorBody, Scenario, TriggerResult, Variant } from "@/lib/types";

const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand";
const BUTTON = `inline-flex items-center gap-2 rounded-md border border-control bg-raised px-3 py-1.5 transition-colors duration-150 hover:bg-surface disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`;

type Run = { request: DemoTrigger; result: TriggerResult };
type Phase =
  | { kind: "idle" }
  | { kind: "triggering" }
  | { kind: "polling"; run: Run }
  | { kind: "timeout"; run: Run; latest: Extract<PollOutcome, { kind: "timeout" }>["latest"] }
  | { kind: "navigating"; run: Run }
  | { kind: "no_trace_id"; run: Run }
  | { kind: "error"; error: ErrorBody["error"]; status: number }
  | { kind: "reset" };

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

function RadioGroup<T extends string>({
  legend,
  name,
  value,
  options,
  onChange,
  disabled,
}: {
  legend: string;
  name: string;
  value: T;
  options: { value: T; label: string; hint: string }[];
  onChange: (v: T) => void;
  disabled: boolean;
}) {
  return (
    <fieldset className="flex flex-col gap-2" disabled={disabled}>
      <legend className="mb-1 font-mono text-sm font-semibold">{legend}</legend>
      <div className="flex flex-wrap gap-2">
        {options.map((o) => (
          <label
            key={o.value}
            className="flex cursor-pointer items-start gap-2 rounded-md border border-control bg-raised px-3 py-2 has-checked:border-brand has-checked:bg-brand-tint has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-brand"
          >
            <input
              type="radio"
              name={name}
              value={o.value}
              checked={value === o.value}
              onChange={() => onChange(o.value)}
              className="mt-1 accent-brand focus-visible:outline-none"
            />
            <span className="flex flex-col">
              <span>{o.label}</span>
              <span className="text-xs text-fg-muted">{o.hint}</span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function ResultCard({ run }: { run: Run }) {
  const { request, result } = run;
  const corrected = request.variant === "fixed";
  const afterLabel = corrected
    ? `Corrected code path: balance after ${request.scenario === "failure" ? "failure" : "checkout"}`
    : "Balance after";
  return (
    <section aria-labelledby="demo-result" className="flex flex-col gap-3 rounded-md border border-line bg-surface p-4">
      <h2 id="demo-result" className="font-mono text-base font-semibold">
        Result
      </h2>
      <dl className="grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-[max-content_1fr]">
        <dt className="text-fg-muted">Scenario · variant</dt>
        <dd className="font-mono">
          {request.scenario} · {request.variant}
        </dd>
        <dt className="text-fg-muted">HTTP status</dt>
        <dd>
          <StatusBadge kind="status" value={result.http_status} />
        </dd>
        <dt className="text-fg-muted">Balance before</dt>
        <dd className="font-mono tabular-nums">{formatRupiah(result.balance_before)}</dd>
        <dt className="text-fg-muted">{afterLabel}</dt>
        <dd className="font-mono tabular-nums">{formatRupiah(result.balance_after)}</dd>
        <dt className="text-fg-muted">Orders created</dt>
        <dd className="font-mono tabular-nums">{result.order_count}</dd>
        <dt className="text-fg-muted">Trace</dt>
        <dd className="break-all font-mono text-[13px]">{result.trace_id ?? "none returned"}</dd>
      </dl>
    </section>
  );
}

function errorMessage(status: number, error: ErrorBody["error"]): string {
  if (status === 429) {
    return error.code === "demo_busy"
      ? "Another demo checkout is running. Try again in a moment."
      : "Demo rate limit reached. Try again later.";
  }
  return error.message;
}

/** Interactive checkout demo (Req 19.1, 19.5–19.8, 19.12). Shows only data actually received. */
export function DemoPanel() {
  const router = useRouter();
  const [scenario, setScenario] = useState<Scenario>("failure");
  const [variant, setVariant] = useState<Variant>("buggy");
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [resetting, setResetting] = useState(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  async function poll(run: Run) {
    setPhase({ kind: "polling", run });
    const outcome = await pollTrace(getTrace, {
      traceId: run.result.trace_id,
      scenario: run.request.scenario,
      sleep,
      now: () => performance.now(),
    });
    if (!alive.current) return;
    if (outcome.kind === "ready") {
      setPhase({ kind: "navigating", run });
      router.push(outcome.href);
    } else if (outcome.kind === "timeout") {
      setPhase({ kind: "timeout", run, latest: outcome.latest });
    } else {
      setPhase({ kind: "no_trace_id", run });
    }
  }

  async function trigger() {
    const request: DemoTrigger = { scenario, variant };
    setPhase({ kind: "triggering" });
    const r = await triggerDemo(request);
    if (!alive.current) return;
    if (!r.ok) {
      setPhase({ kind: "error", error: r.error, status: r.status });
      return;
    }
    const run = { request, result: r.data };
    if (run.result.trace_id === null) setPhase({ kind: "no_trace_id", run }); // never poll null
    else await poll(run);
  }

  async function reset(userId: string) {
    setResetting(true);
    const r = await resetDemo({ session_user_id: userId });
    if (!alive.current) return;
    setResetting(false);
    setPhase(r.ok ? { kind: "reset" } : { kind: "error", error: r.error, status: r.status });
  }

  const busy = phase.kind === "triggering" || phase.kind === "polling" || phase.kind === "navigating";
  const run = "run" in phase ? phase.run : null;

  let status = "";
  if (phase.kind === "triggering") status = "Running checkout…";
  else if (phase.kind === "polling")
    status = `Waiting for BlackBox to record trace ${phase.run.result.trace_id ?? ""}…`;
  else if (phase.kind === "navigating") status = "Trace recorded. Opening it…";
  else if (phase.kind === "timeout") status = "Still processing.";
  else if (phase.kind === "reset") status = "Demo user removed.";
  else if (phase.kind === "error") status = errorMessage(phase.status, phase.error);

  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-4 rounded-md border border-line bg-surface p-4">
        <RadioGroup
          legend="Scenario"
          name="scenario"
          value={scenario}
          onChange={setScenario}
          disabled={busy}
          options={[
            { value: "failure", label: "Failure", hint: "The order insert fails" },
            { value: "success", label: "Success", hint: "The order insert succeeds" },
          ]}
        />
        <RadioGroup
          legend="Variant"
          name="variant"
          value={variant}
          onChange={setVariant}
          disabled={busy}
          options={[
            { value: "buggy", label: "Buggy", hint: "Debits before inserting the order" },
            { value: "fixed", label: "Fixed", hint: "Corrected code path" },
          ]}
        />
        <button
          type="button"
          onClick={() => void trigger()}
          disabled={busy}
          className={`inline-flex items-center gap-2 self-start rounded-md bg-brand px-4 py-2 font-medium text-canvas transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`}
        >
          <Play aria-hidden="true" className="size-4" />
          Run checkout
        </button>
      </section>

      <p aria-live="polite" role="status" className="text-fg-muted">
        {status}
      </p>

      {run ? <ResultCard run={run} /> : null}

      {phase.kind === "timeout" ? (
        <section className="flex flex-col items-start gap-3 rounded-md border border-warn bg-warn-tint p-4">
          <h2 className="flex items-center gap-2 font-mono text-base font-semibold text-warn">
            <Clock aria-hidden="true" className="size-4" />
            Still processing
          </h2>
          <p className="break-all text-fg">
            Trace <span className="font-mono">{phase.run.result.trace_id}</span> is not complete yet.
          </p>
          {phase.latest === null ? (
            <p className="text-fg">No trace data has been received yet.</p>
          ) : (
            <>
              <p className="flex flex-wrap items-center gap-2 text-fg">
                Completeness: <StatusBadge kind="completeness" value={phase.latest.completeness} />
              </p>
              <p className="text-fg">Incident recorded: {phase.latest.incident_id ? "yes" : "no"}</p>
              {phase.latest.anomalies.length > 0 ? (
                <ul className="flex flex-col gap-1">
                  {phase.latest.anomalies.map((a) => (
                    <li key={a}>
                      <StatusBadge kind="anomaly" value={a} />
                    </li>
                  ))}
                </ul>
              ) : null}
            </>
          )}
          <div className="flex flex-wrap gap-2">
            <Link
              href={`/traces/${encodeURIComponent(phase.run.result.trace_id ?? "")}`}
              className={`rounded-md border border-control px-3 py-1.5 transition-colors duration-150 hover:bg-raised ${FOCUS}`}
            >
              View trace →
            </Link>
            <button type="button" onClick={() => void poll(phase.run)} className={BUTTON}>
              <RotateCw aria-hidden="true" className="size-4" />
              Check again
            </button>
          </div>
        </section>
      ) : null}

      {phase.kind === "no_trace_id" ? (
        <ErrorState
          code="no_trace_id"
          message="The demo did not return a trace id."
          retry={() => void trigger()}
        />
      ) : null}

      {phase.kind === "error" ? (
        <ErrorState
          code={phase.error.code}
          message={errorMessage(phase.status, phase.error)}
          retry={() => void trigger()}
        />
      ) : null}

      {run && !busy ? (
        <button
          type="button"
          onClick={() => void reset(run.result.session_user_id)}
          disabled={resetting}
          className={`self-start ${BUTTON}`}
        >
          <Trash2 aria-hidden="true" className="size-4" />
          Reset this demo user
        </button>
      ) : null}
    </div>
  );
}
