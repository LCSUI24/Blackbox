"use client";
import { ChevronRight, CircleX, Loader2, Play, Terminal, Wallet, Timer } from "lucide-react";
import type { ReactNode } from "react";
import { StatusBadge, VERDICT } from "@/components/StatusBadge";
import { BUTTON, BUTTON_PRIMARY, FOCUS, Panel } from "@/components/ui";
import { formatRupiah, formatUtc } from "@/lib/format";
import type { Outcome, Run, TestArtifact, Verdict, Verification } from "@/lib/types";

export const HASH = "break-all font-mono text-[13px]";
export const GRID = "grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-[max-content_1fr]";
const EYEBROW = "font-mono text-xs font-medium uppercase tracking-[0.14em]";
const SUMMARY = `flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-md px-3 font-mono text-xs text-fg-muted transition-colors duration-150 hover:text-fg md:min-h-8 [&::-webkit-details-marker]:hidden ${FOCUS}`;

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-fg-muted">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  );
}

// Only VERIFIED gets the ok tone, the gradient, the shadow and the drawn ring.
const HERO: Record<Verdict, { box: string; text: string }> = {
  VERIFIED: {
    box: "border-ok bg-ok-tint bg-[radial-gradient(120%_140%_at_0%_0%,rgb(63_185_80/0.2),transparent_55%)] shadow-drawer",
    text: "text-ok",
  },
  NOT_VERIFIED: { box: "border-incident bg-incident-tint", text: "text-incident" },
  INCONCLUSIVE: { box: "border-warn bg-warn-tint", text: "text-warn" },
};

/** Verdict hero with its scope, artifact id and hashes, each shown once (Req 7.1, 7.5). */
export function VerdictBanner({ verification: v }: { verification: Verification }) {
  const { box, text } = HERO[v.verdict];
  const { Icon, label } = VERDICT[v.verdict];
  const verified = v.verdict === "VERIFIED";
  return (
    <div className={`flex animate-rise flex-col gap-4 rounded-lg border p-5 ${box}`}>
      <div className="flex flex-wrap items-center gap-4">
        <span className="relative grid size-16 shrink-0 place-items-center rounded-full bg-sunken/60">
          {verified ? (
            <svg aria-hidden="true" viewBox="0 0 64 64" className={`absolute inset-0 size-16 -rotate-90 ${text}`}>
              <circle cx="32" cy="32" r="30" fill="none" stroke="currentColor" strokeWidth="2" pathLength={1} className="animate-draw" />
            </svg>
          ) : null}
          <Icon aria-hidden="true" className={`size-9 shrink-0 ${text}`} />
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <p className={`${EYEBROW} text-fg-muted`}>Replay verdict</p>
          <h3 className={`font-mono text-2xl font-semibold ${text}`}>{label}</h3>
          <p className="text-fg-muted">{v.scope}</p>
        </div>
      </div>
      <dl className={`${GRID} rounded-md border border-line bg-sunken/70 p-3`}>
        <Field label="Artifact">
          <span className={HASH}>Applies to artifact {v.test_artifact_id}</span>
        </Field>
        <Field label="test_hash">
          <span className={HASH}>{v.test_hash}</span>
        </Field>
        <Field label="fixture_hash">
          <span className={HASH}>{v.fixture_hash}</span>
        </Field>
      </dl>
    </div>
  );
}

/** First `AssertionError…` line of the captured pytest output (native or `E   ` prefixed), else null. */
export function failingAssertion(output: string): string | null {
  return output.match(/^(?:E\s+)?AssertionError\b.*$/m)?.[0].replace(/^E\s+/, "").trim() ?? null;
}

// `assert <int> == <int>`, or pytest's rendering of the debit assertion `assert <int> == (<int> - <int>)`.
const ASSERT_EQ = /^(?:E[ \t]+)?(?:AssertionError:[ \t]*)?assert (-?\d+) == (?:(-?\d+)|\((-?\d+) - (-?\d+)\))[ \t]*$/m;
/** `{actual, expected}` from the first matching assertion line, else null (Property 6). */
export function assertionBalances(output: string): { actual: number; expected: number } | null {
  const m = ASSERT_EQ.exec(output);
  if (!m) return null;
  const ints = [m[1], m[2], m[3], m[4]].map((s) => (s === undefined ? 0 : Number(s)));
  if (!ints.every(Number.isSafeInteger)) return null;
  const [actual, single, a, b] = ints;
  const expected = m[2] !== undefined ? single : a - b;
  return Number.isSafeInteger(expected) ? { actual, expected } : null;
}

/** Expected balance per invariant from the artifact fixture (7.9); null when not computable. */
function expectedBalance(test: TestArtifact): number | null {
  const { initial_balance: i, amount } = test.fixture;
  if (!Number.isSafeInteger(i)) return null;
  if (test.invariant_id === "failed_checkout_keeps_balance") return i;
  if (test.invariant_id === "checkout_debits_once" && Number.isSafeInteger(amount)) {
    return Number.isSafeInteger(i - amount) ? i - amount : null;
  }
  return null;
}

/** Balances backed by stored evidence only; null means "Not available" (Req 7.2, 7.3). */
export function balanceEvidence(test: TestArtifact | null, v: Verification) {
  const expected = test !== null && test.id === v.test_artifact_id ? expectedBalance(test) : null;
  const parsed = assertionBalances(failingAssertion(v.buggy.output) ?? "");
  return {
    expected,
    buggyActual: expected !== null && parsed?.expected === expected ? parsed.actual : null,
    fixedHeld: v.fixed.outcome === "PASS",
  };
}

// <meter> styled through pseudo-elements, so no `style=` width (structure steering); literal per tone for Tailwind.
const TRACK =
  "h-2 w-full appearance-none rounded-sm bg-overlay [&::-moz-meter-bar]:rounded-sm [&::-moz-meter-bar]:bg-none [&::-webkit-meter-bar]:rounded-sm [&::-webkit-meter-bar]:border-0 [&::-webkit-meter-bar]:bg-none [&::-webkit-meter-bar]:bg-overlay [&::-webkit-meter-optimum-value]:rounded-sm [&::-webkit-meter-optimum-value]:bg-none";
const BAR = {
  neutral: `${TRACK} [&::-moz-meter-bar]:bg-fg-muted [&::-webkit-meter-optimum-value]:bg-fg-muted`,
  incident: `${TRACK} [&::-moz-meter-bar]:bg-incident [&::-webkit-meter-optimum-value]:bg-incident`,
  ok: `${TRACK} [&::-moz-meter-bar]:bg-ok [&::-webkit-meter-optimum-value]:bg-ok`,
  info: `${TRACK} [&::-moz-meter-bar]:bg-info [&::-webkit-meter-optimum-value]:bg-info`,
} as const;

function BarRow({ label, note, value, max, tone, children }: {
  label: string;
  note: string;
  value: number | null;
  max: number;
  tone: keyof typeof BAR;
  children: ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
        <dt className="text-sm">
          {label} <span className="text-xs text-fg-subtle">· {note}</span>
        </dt>
        <dd className="font-mono text-[13px] tabular-nums">{children}</dd>
      </div>
      {value === null ? (
        <div aria-hidden="true" className="h-2 rounded-sm border border-dashed border-line-strong" />
      ) : (
        <meter aria-hidden="true" min={0} max={max} value={value} className={BAR[tone]} />
      )}
    </div>
  );
}

const NA = <span className="text-fg-subtle">Not available</span>;

function BalancePanel({ test, verification }: { test: TestArtifact | null; verification: Verification }) {
  const { expected, buggyActual, fixedHeld } = balanceEvidence(test, verification);
  const max = Math.max(1, expected ?? 0, buggyActual ?? 0);
  const gap = expected !== null && buggyActual !== null ? expected - buggyActual : 0;
  const debit = test?.invariant_id === "checkout_debits_once";
  return (
    <div className="flex min-w-0 flex-col gap-3 rounded-lg border border-line-strong bg-surface p-4">
      <h3 className="flex items-center gap-2 font-mono text-sm font-semibold">
        <Wallet aria-hidden="true" className="size-4 shrink-0 text-fg-muted" />
        {debit ? "Balance after the successful checkout" : "Balance after the failed checkout"}
      </h3>
      <dl className="flex flex-col gap-3">
        <BarRow
          label="Expected"
          note={debit ? "fixture initial_balance − amount" : "fixture initial_balance"}
          value={expected}
          max={max}
          tone="neutral"
        >
          {expected === null ? NA : formatRupiah(expected)}
        </BarRow>
        <BarRow label="Buggy run" note="from the failing assertion" value={buggyActual} max={max} tone="incident">
          {buggyActual === null ? NA : formatRupiah(buggyActual)}
        </BarRow>
        <BarRow
          label="Fixed run"
          note="test assertion"
          value={fixedHeld ? expected : null}
          max={max}
          tone="ok"
        >
          {fixedHeld ? <span className="text-ok">Assertion held (balance == expected)</span> : NA}
        </BarRow>
      </dl>
      {gap !== 0 ? (
        <p className="text-sm text-fg-muted">
          The buggy run differs from the expected balance by{" "}
          <span className="font-mono text-incident tabular-nums">{formatRupiah(Math.abs(gap))}</span>.
        </p>
      ) : null}
    </div>
  );
}

const ms = (d: number | null) => (d === null ? "—" : `${d.toLocaleString("en-US")} ms`);

function DurationPanel({ buggy, fixed }: { buggy: Run; fixed: Run }) {
  const max = Math.max(1, buggy.duration_ms ?? 0, fixed.duration_ms ?? 0);
  return (
    <div className="flex min-w-0 flex-col gap-3 rounded-lg border border-line-strong bg-surface p-4">
      <h3 className="flex items-center gap-2 font-mono text-sm font-semibold">
        <Timer aria-hidden="true" className="size-4 shrink-0 text-fg-muted" />
        Run duration
      </h3>
      <dl className="flex flex-col gap-3">
        <BarRow label="buggy" note="sandbox run" value={buggy.duration_ms} max={max} tone="info">
          {ms(buggy.duration_ms)}
        </BarRow>
        <BarRow label="fixed" note="sandbox run" value={fixed.duration_ms} max={max} tone="info">
          {ms(fixed.duration_ms)}
        </BarRow>
      </dl>
    </div>
  );
}

const ACCENT: Record<Outcome, string> = {
  FAIL_EXPECTED: "border-t-info",
  PASS: "border-t-ok",
  INCONCLUSIVE: "border-t-warn",
};

function Stat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5 rounded-md bg-sunken px-2.5 py-2">
      <dt className="text-xs text-fg-subtle">{label}</dt>
      <dd className="truncate font-mono text-[13px] tabular-nums">{value}</dd>
    </div>
  );
}

function RunCard({ title, phase, run }: { title: string; phase: string; run: Run }) {
  const assertion = failingAssertion(run.output);
  const variant = run.variant ?? "none";
  return (
    <section
      aria-label={title}
      className={`flex min-w-0 flex-col gap-3 rounded-lg border border-t-2 border-line-strong bg-raised p-4 ${ACCENT[run.outcome]}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 flex-col gap-0.5">
          <p className={`${EYEBROW} text-fg-subtle`}>{phase}</p>
          <h3 className="font-mono text-base font-semibold">{title}</h3>
        </div>
        <StatusBadge kind="outcome" value={run.outcome} />
      </div>
      <dl className="grid grid-cols-3 gap-2">
        <Stat label="Variant" value={variant} />
        <Stat label="Exit code" value={run.exit_code ?? "—"} />
        <Stat label="Status" value={run.status} />
      </dl>
      {assertion ? (
        <div className="flex min-w-0 flex-col gap-1 rounded-md border border-incident bg-incident-tint px-3 py-2">
          <span className="flex items-center gap-1.5 text-xs font-medium text-incident">
            <CircleX aria-hidden="true" className="size-3.5 shrink-0" />
            Failing assertion
          </span>
          <code className="break-all font-mono text-[13px] text-fg">{assertion}</code>
        </div>
      ) : null}
      <details className="group min-w-0 rounded-md border border-line bg-sunken">
        <summary className={SUMMARY}>
          <ChevronRight aria-hidden="true" className="size-3.5 shrink-0 transition-transform duration-200 group-open:rotate-90" />
          <Terminal aria-hidden="true" className="size-3.5 shrink-0" />
          Raw output
          <span className="ml-auto truncate tabular-nums">pytest · {variant}</span>
        </summary>
        <pre
          tabIndex={0}
          className={`max-h-64 overflow-auto whitespace-pre-wrap break-all border-t border-line p-3 font-mono text-[13px] ${FOCUS}`}
        >
          {run.output || "(no output)"}
        </pre>
      </details>
    </section>
  );
}

function TechnicalDetails({ v }: { v: Verification }) {
  const runs = [
    ["Buggy run", v.buggy],
    ["Fixed run", v.fixed],
  ] as const;
  return (
    <details className="group min-w-0 rounded-lg border border-line-strong bg-surface">
      <summary className={SUMMARY}>
        <ChevronRight aria-hidden="true" className="size-3.5 shrink-0 transition-transform duration-200 group-open:rotate-90" />
        Technical details
      </summary>
      <dl className={`${GRID} border-t border-line p-4 text-sm`}>
        <Field label="Verification id">
          <span className={HASH}>{v.id}</span>
        </Field>
        <Field label="Artifact id">
          <span className={HASH}>{v.test_artifact_id}</span>
        </Field>
        <Field label="Started">{formatUtc(v.started_at)}</Field>
        <Field label="Finished">{formatUtc(v.finished_at)}</Field>
        {runs.flatMap(([name, run]) =>
          (["buggy", "fixed"] as const).map((k) => (
            <Field key={`${name}-${k}`} label={`${name} · code_sha256 ${k}`}>
              <span className={HASH}>{run.code_sha256?.[k] ?? "—"}</span>
            </Field>
          )),
        )}
      </dl>
    </details>
  );
}

/** Verification_Panel: the "Verify" region with the verdict hero and before/after proof (Req 7.1 to 7.6). */
export function VerificationPanel({
  test,
  verification,
  replayEnabled,
  busy,
  locked,
  current,
  error,
  onVerify,
}: {
  test: TestArtifact | null;
  verification: Verification | null;
  replayEnabled: boolean;
  /** This action is running. */
  busy: boolean;
  /** Any action is running. */
  locked: boolean;
  /** Verify is the current step, so its button is the primary action. */
  current: boolean;
  error: ReactNode;
  onVerify: () => void;
}) {
  const reason = !replayEnabled ? "Replay is disabled on this host" : test === null ? "Generate a test first" : null;
  return (
    <Panel title="Verify">
      <button
        type="button"
        onClick={onVerify}
        disabled={reason !== null || locked}
        aria-busy={busy}
        aria-describedby={reason ? "verify-reason" : undefined}
        className={`${current ? BUTTON_PRIMARY : BUTTON} self-start`}
      >
        {busy ? (
          <Loader2 aria-hidden="true" className="size-4 animate-spin" />
        ) : (
          <Play aria-hidden="true" className="size-4" />
        )}
        {busy ? "Verifying… (up to 90 s)" : "Reproduce & verify"}
      </button>
      {reason ? (
        <p id="verify-reason" className="text-fg-muted">
          {reason}
        </p>
      ) : null}
      {error}
      {verification ? (
        <div className="flex flex-col gap-4">
          {replayEnabled ? null : (
            <p className="text-fg-muted">Recorded run · {formatUtc(verification.finished_at)}</p>
          )}
          <VerdictBanner verification={verification} />
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <RunCard title="Buggy run" phase="Before" run={verification.buggy} />
            <RunCard title="Fixed run" phase="After" run={verification.fixed} />
          </div>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <BalancePanel test={test} verification={verification} />
            <DurationPanel buggy={verification.buggy} fixed={verification.fixed} />
          </div>
          <TechnicalDetails v={verification} />
        </div>
      ) : (
        <p className="rounded-md border border-dashed border-line-strong p-3 text-sm text-fg-muted">
          Runs the generated test against the bundled buggy and fixed code in an isolated sandbox, then shows
          both outcomes side by side.
        </p>
      )}
    </Panel>
  );
}
