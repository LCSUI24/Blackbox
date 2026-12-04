"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  AudioLines,
  BatteryFull,
  Bluetooth,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  Clock,
  Play,
  RotateCw,
  Trash2,
  Wallet,
} from "lucide-react";
import { ErrorState } from "@/components/ErrorState";
import { ProductIllustration } from "@/components/ProductIllustration";
import { StatusBadge } from "@/components/StatusBadge";
import { BUTTON, BUTTON_PRIMARY, CARD, Panel } from "@/components/ui";
import { getTrace, resetDemo, triggerDemo } from "@/lib/bff";
import { formatRupiah } from "@/lib/format";
import { pollTrace, type PollOutcome } from "@/lib/poll";
import type { DemoTrigger, ErrorBody, Scenario, TriggerResult, Variant } from "@/lib/types";

// Mirrors examples/checkout-demo: db.py:102 create_demo_user(balance=500_000), demo.py:18 CHECKOUT_AMOUNT = 150_000.
export const SCENARIO = { balance: 500_000, price: 150_000 } as const;

/** Result state from the response only (Req 8.2): success needs < 500 and an order; failure is ≥ 500. */
export function outcome(result: TriggerResult): "success" | "failure" | null {
  if (result.http_status >= 500) return "failure";
  return result.order_count > 0 ? "success" : null;
}

/** Money taken without an order, computed only from the response (Req 5.4). */
export function consequence(result: TriggerResult): { charged: number } | null {
  return result.http_status >= 500 && result.balance_after < result.balance_before && result.order_count === 0
    ? { charged: result.balance_before - result.balance_after }
    : null;
}

/** Order created but more than the price taken, computed only from the response (Req 7.7). */
export function overcharge(result: TriggerResult, price: number): { charged: number; extra: number } | null {
  const charged = result.balance_before - result.balance_after;
  return result.http_status < 500 && result.order_count > 0 && charged > price
    ? { charged, extra: charged - price }
    : null;
}

/** Text of the overcharge line, e.g. "HTTP 200 · order created · charged Rp 300,000 — Rp 150,000 more than the price". */
export function overchargeText(result: TriggerResult, o: { charged: number; extra: number }): string {
  return `HTTP ${result.http_status} · order created · charged ${formatRupiah(o.charged)} — ${formatRupiah(o.extra)} more than the price`;
}

const SCENARIO_TAG = "rounded border border-control px-1.5 py-0.5 font-sans text-xs font-normal text-fg-muted";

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
      <div className="flex flex-col gap-2">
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
  const c = consequence(result);
  const over = overcharge(result, SCENARIO.price);
  const state = outcome(result);
  const tone =
    state === "failure"
      ? { border: "border-incident", text: "text-incident", Icon: CircleAlert, title: "Checkout failed" }
      : state === "success"
        ? { border: "border-ok", text: "text-ok", Icon: CircleCheck, title: "Order placed" }
        : { border: "border-line-strong", text: "text-fg-muted", Icon: CircleDashed, title: "Checkout returned" };
  return (
    <section
      aria-labelledby="demo-result"
      className={`flex min-w-0 flex-col gap-4 rounded-lg border bg-surface bg-sheen p-4 shadow-card md:p-5 ${tone.border}`}
    >
      <div className="flex flex-wrap items-center gap-3">
        <tone.Icon aria-hidden="true" className={`size-6 shrink-0 ${tone.text}`} />
        <h2 id="demo-result" className={`text-lg font-semibold tracking-tight ${tone.text}`}>
          {tone.title}
        </h2>
        <StatusBadge kind="status" value={result.http_status} />
      </div>
      {c ? (
        <p className="flex items-start gap-2 rounded-md border border-incident bg-incident-tint px-3 py-2 text-fg">
          <Wallet aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-incident" />
          <span>
            Charged <span className="font-mono tabular-nums">{formatRupiah(c.charged)}</span>, no order
            created, HTTP {result.http_status}
          </span>
        </p>
      ) : over ? (
        <p className="flex items-start gap-2 rounded-md border border-incident bg-incident-tint px-3 py-2 text-fg">
          <Wallet aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-incident" />
          <span>{overchargeText(result, over)}</span>
        </p>
      ) : state === "success" ? (
        <p className="flex items-start gap-2 rounded-md border border-ok bg-ok-tint px-3 py-2 text-fg">
          <CircleCheck aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-ok" />
          <span>
            {result.order_count} order{result.order_count === 1 ? "" : "s"} created, HTTP{" "}
            {result.http_status}
          </span>
        </p>
      ) : null}
      <dl className="grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-[max-content_1fr]">
        <dt className="text-fg-muted">Scenario · variant</dt>
        <dd className="font-mono">
          {request.scenario} · {request.variant}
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
      variant: run.request.variant,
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
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[1fr_20rem]">
        <section
          aria-labelledby="demo-product"
          className={`grid min-w-0 grid-cols-1 gap-5 p-4 md:grid-cols-2 md:p-5 lg:grid-cols-1 xl:grid-cols-2 ${CARD}`}
        >
          <ProductIllustration />
          <div className="flex min-w-0 flex-col gap-4">
            <div className="flex flex-col gap-2">
              <p className="flex flex-wrap items-center gap-2 font-mono text-xs uppercase tracking-[0.14em] text-fg-subtle">
                Synthetic product <span className={SCENARIO_TAG}>Demo data</span>
              </p>
              <h2 id="demo-product" className="text-xl font-semibold tracking-tight text-fg md:text-2xl">
                Recorder One wireless headphones
              </h2>
              <p className="max-w-prose text-sm text-fg-muted">
                Over-ear headphones in a flight-recorder finish with orange calibration marks. A
                made-up catalog item: nothing is sold or shipped.
              </p>
            </div>
            <p className="flex flex-wrap items-baseline gap-2">
              <span className="font-mono text-2xl font-semibold tabular-nums text-fg md:text-3xl">
                {formatRupiah(SCENARIO.price)}
              </span>
              <span className={SCENARIO_TAG}>Scenario</span>
            </p>
            <ul className="flex flex-wrap gap-2 text-sm text-fg-muted">
              {(
                [
                  [Bluetooth, "Wireless"],
                  [AudioLines, "Noise cancelling"],
                  [BatteryFull, "40 h battery"],
                ] as const
              ).map(([Icon, label]) => (
                <li
                  key={label}
                  className="inline-flex items-center gap-1.5 rounded-md border border-line bg-raised px-2.5 py-1"
                >
                  <Icon aria-hidden="true" className="size-3.5 text-brand" />
                  {label}
                </li>
              ))}
            </ul>
            <p className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-line bg-sunken px-3 py-2">
              <span className="inline-flex items-center gap-2 text-fg-muted">
                <Wallet aria-hidden="true" className="size-4 text-fg-subtle" />
                Wallet balance
              </span>
              <span className="flex items-center gap-2 font-mono tabular-nums">
                {formatRupiah(SCENARIO.balance)} <span className={SCENARIO_TAG}>Scenario</span>
              </span>
            </p>
            <div className="flex flex-col gap-2 border-t border-line pt-4">
              <h3 className="text-sm font-semibold text-fg-muted">Order summary</h3>
              <dl className="flex flex-col gap-2">
                {(
                  [
                    ["Item price", SCENARIO.price, "Scenario"],
                    ["Wallet balance", SCENARIO.balance, "Scenario"],
                    ["Balance after purchase", SCENARIO.balance - SCENARIO.price, "Expected"],
                  ] as const
                ).map(([label, value, tag], i) => (
                  <div
                    key={label}
                    className={`flex flex-wrap items-center justify-between gap-x-4 gap-y-1 ${i === 2 ? "border-t border-dashed border-line pt-2 font-semibold" : ""}`}
                  >
                    <dt className={i === 2 ? "text-fg" : "text-fg-muted"}>{label}</dt>
                    <dd className="flex items-center gap-2 font-mono tabular-nums">
                      {formatRupiah(value)} <span className={SCENARIO_TAG}>{tag}</span>
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
            <button
              type="button"
              onClick={() => void trigger()}
              disabled={busy}
              className={`h-11 w-full ${BUTTON_PRIMARY}`}
            >
              <Play aria-hidden="true" className="size-4" />
              Run checkout
            </button>
          </div>
        </section>

        <Panel title="Developer controls">
          <p className="text-sm text-fg-muted">
            Choose what the checkout does and which code path runs. The storefront stays the same.
          </p>
          <RadioGroup
            legend="Scenario"
            name="scenario"
            value={scenario}
            onChange={setScenario}
            disabled={busy}
            options={[
              { value: "failure", label: "Failure", hint: "The order insert fails" },
              { value: "success", label: "Success", hint: "The order insert succeeds" },
              {
                value: "double_charge",
                label: "Double charge",
                hint: "A lost commit acknowledgement makes checkout retry; buggy returns HTTP 200 and debits twice",
              },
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
        </Panel>
      </div>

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
              className={BUTTON}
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
