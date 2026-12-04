"use client";
import Link from "next/link";
import { useState } from "react";
import {
  ArrowUpRight,
  CircleCheck,
  FlaskConical,
  Lightbulb,
  ListChecks,
  Loader2,
  Scale,
  Sparkles,
  type LucideIcon,
} from "lucide-react";
import { CodeBlock } from "@/components/CodeBlock";
import { ErrorState } from "@/components/ErrorState";
import { BUTTON, BUTTON_PRIMARY, FOCUS, Panel } from "@/components/ui";
import { Field, GRID, HASH, VerificationPanel } from "@/components/VerificationPanel";
import { analyzeIncident, generateTest, verifyTest } from "@/lib/bff";
import type { Analysis, ErrorBody, Investigation, Result, SupportedInvariant, TestArtifact } from "@/lib/types";
// Same text as the API's INVARIANT_TEXT (services/api/api/investigation.py), shown before a test exists.
const INVARIANT_TEXT: Record<SupportedInvariant, string> = {
  failed_checkout_keeps_balance: "A failed checkout leaves balance and order count unchanged",
  checkout_debits_once: "A successful checkout debits the balance once, by the order amount",
};
const UNSUPPORTED = "Replay not supported for this invariant";
const EYEBROW = "font-mono text-xs font-medium uppercase tracking-[0.14em] text-fg-subtle";
export type Action = "analyze" | "generate" | "verify";
export type ActionError = { action: Action; code: string; message: string };
export type StepState = "done" | "current" | "pending" | "unavailable";
// Hints never use verdict wording: the page may not claim a result before a verification exists.
const STEPS = [
  { name: "Analyze", hint: "Evidence-based hypothesis from the trace" },
  { name: "Approve", hint: "Confirm the invariant the test asserts" },
  { name: "Generate", hint: "Render the pytest and its fixture" },
  { name: "Verify", hint: "Runs the test on both code versions" },
] as const;
/**
 * Per-step state in STEPS order: done by data, current = first not done, rest pending. With
 * replay disabled on this host an unverified Verify is unavailable, never current.
 */
export function stepState(
  inv: Pick<Investigation, "analysis" | "test" | "verification">,
  approved: boolean,
  replayEnabled = true,
): StepState[] {
  const done = [inv.analysis !== null, approved || inv.test !== null, inv.test !== null, inv.verification !== null];
  const cur = done.findIndex((d, i) => !d && (i < 3 || replayEnabled));
  return done.map((d, i) =>
    d ? "done" : i === 3 && !replayEnabled ? "unavailable" : i === cur ? "current" : "pending",
  );
}
/** Sends the generate request only for an approved, supported invariant (Req 6.4; 7.5). */
export function requestTest(
  incidentId: string,
  approved: boolean,
  invariantId: SupportedInvariant | null,
): Promise<Result<TestArtifact>> | null {
  return approved && invariantId !== null
    ? generateTest(incidentId, { invariant_id: invariantId, approved: true })
    : null;
}
/** Same filename as the API export (`GET /tests/{id}/export`). */
function download(test: TestArtifact) {
  const url = URL.createObjectURL(new Blob([test.code], { type: "text/x-python" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `test_checkout_v1_${test.id.slice(0, 8)}.py`;
  a.click();
  URL.revokeObjectURL(url);
}
const STEP_CLASS: Record<StepState, string> = {
  done: "border-line text-fg-muted",
  current: "border-brand bg-brand-tint text-fg",
  pending: "border-line text-fg-subtle",
  unavailable: "border-dashed border-line text-fg-subtle",
};
const SEGMENT: Record<StepState, string> = {
  done: "bg-ok",
  current: "bg-brand",
  pending: "bg-overlay",
  unavailable: "bg-transparent border border-dashed border-line",
};
const UNAVAILABLE_HINT = "Replay is disabled on this host; Generate is the final available stage";
function Stepper({ states }: { states: StepState[] }) {
  const cur = states.indexOf("current");
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-3">
        <p className="shrink-0 font-mono text-xs text-fg-muted tabular-nums">
          {cur !== -1
            ? `Step ${cur + 1} of 4`
            : states[3] === "unavailable"
              ? "Final available stage reached"
              : "Step 4 of 4"}
        </p>
        <div aria-hidden="true" className="grid flex-1 grid-cols-4 gap-1">
          {states.map((s, i) => (
            <span key={i} className={`h-1 rounded-full transition-colors duration-150 ${SEGMENT[s]}`} />
          ))}
        </div>
      </div>
      <ol aria-label="Investigation progress" className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {STEPS.map((s, i) => (
          <li
            key={s.name}
            aria-current={states[i] === "current" ? "step" : undefined}
            className={`flex items-start gap-2 rounded-md border p-2 transition-colors duration-150 ${STEP_CLASS[states[i]]}`}
          >
            {states[i] === "done" ? (
              <CircleCheck aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-ok" />
            ) : (
              <span aria-hidden="true" className="mt-0.5 w-4 shrink-0 text-center font-mono text-xs">
                {i + 1}
              </span>
            )}
            <span className="flex min-w-0 flex-col">
              <span className="font-mono text-sm font-semibold">
                {s.name}
                <span className="sr-only"> ({states[i]})</span>
              </span>
              <span className="text-xs">{states[i] === "unavailable" ? UNAVAILABLE_HINT : s.hint}</span>
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}
const SOURCE: Record<Analysis["source"], { Icon: LucideIcon; label: string; chip: string; card: string }> = {
  llm: { Icon: Sparkles, label: "AI", chip: "bg-info-tint text-info", card: "border-info bg-info-tint/40" },
  rules: { Icon: ListChecks, label: "Rule-based fallback", chip: "bg-overlay text-fg-muted", card: "border-line-strong bg-raised" },
};
function SourceChip({ source }: { source: Analysis["source"] }) {
  const { Icon, label, chip } = SOURCE[source];
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-xs font-medium ${chip}`}>
      <Icon aria-hidden="true" className="size-3.5 shrink-0" />
      <span>{label}</span>
    </span>
  );
}
const LEVEL = { low: 1, medium: 2, high: 3 } as const;
/** Three-segment indicator; the level is always text as well (Req 6.1). */
function Confidence({ level }: { level: Analysis["confidence"] }) {
  const n = LEVEL[level];
  return (
    <span className="flex items-center gap-2">
      <span className="text-fg-muted">Confidence</span>
      <span aria-hidden="true" className="flex gap-0.5">
        {[1, 2, 3].map((i) => (
          <span key={i} className={`h-2.5 w-5 rounded-sm ${i <= n ? "bg-fg" : "border border-line-strong bg-overlay"}`} />
        ))}
      </span>
      <span className="font-mono text-[13px] font-medium">{level}</span>
      <span className="sr-only">({n} of 3)</span>
    </span>
  );
}
function sourceNote(a: Analysis): string {
  if (a.source === "llm") return "Model output, accepted only with evidence ids from this trace.";
  return a.llm_attempted
    ? "The AI analysis was unavailable or invalid, so deterministic rules produced this hypothesis."
    : "Deterministic rules produced this hypothesis; no AI call was made.";
}
function AnalysisBody({ analysis, stepByEventId }: { analysis: Analysis; stepByEventId: Record<string, number> }) {
  const known = analysis.evidence_event_ids.filter((id) => stepByEventId[id] !== undefined);
  const unknown = analysis.evidence_event_ids.filter((id) => stepByEventId[id] === undefined);
  return (
    <div className="flex flex-col gap-4">
      <article className={`flex animate-rise flex-col gap-4 rounded-lg border p-4 ${SOURCE[analysis.source].card}`}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <h3 className="font-mono text-sm font-semibold">Hypothesis (evidence-based, not a confirmed diagnosis)</h3>
          <SourceChip source={analysis.source} />
        </div>
        <p className="whitespace-pre-wrap break-words text-base leading-relaxed text-fg">{analysis.root_cause}</p>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-line pt-3 text-sm">
          <Confidence level={analysis.confidence} />
          <span className="text-fg-muted">{sourceNote(analysis)}</span>
        </div>
      </article>
      <div className="flex flex-col gap-2">
        <h4 className={EYEBROW}>Evidence · recorded events</h4>
        {known.length > 0 ? (
          <ul className="grid grid-cols-1 gap-2 md:grid-cols-2">
            {known.map((eid) => {
              const step = stepByEventId[eid];
              return (
                <li
                  key={eid}
                  className="group relative flex min-w-0 items-center gap-3 rounded-md border border-line-strong bg-surface p-3 transition-colors duration-150 hover:border-brand hover:bg-raised active:bg-overlay"
                >
                  <span className="shrink-0 rounded bg-brand-tint px-2 py-1 font-mono text-xs font-semibold text-brand tabular-nums">
                    Step {step + 1}
                  </span>
                  <span className="flex min-w-0 flex-col gap-0.5">
                    <span className="text-xs text-fg-muted">Recorded event · open in rewind</span>
                    {/* The ::after overlay makes the whole card the link target. */}
                    <Link href={`?step=${step}`} className={`${HASH} text-fg after:absolute after:inset-0 after:rounded-md ${FOCUS}`}>
                      {eid}
                    </Link>
                  </span>
                  <ArrowUpRight aria-hidden="true" className="ml-auto size-4 shrink-0 text-fg-subtle group-hover:text-brand" />
                </li>
              );
            })}
          </ul>
        ) : null}
        {unknown.length > 0 ? (
          <div className="flex flex-col gap-1">
            <p className="text-xs text-fg-muted">Not among the loaded events</p>
            <ul className="flex flex-col gap-1 text-fg-muted">
              {unknown.map((eid) => (
                <li key={eid} className={HASH}>
                  {eid}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {analysis.evidence_event_ids.length === 0 ? <p className="text-fg-muted">None</p> : null}
      </div>
      <dl className={GRID}>
        <Field label="Missing context">
          {analysis.missing_context.length === 0 ? (
            "None"
          ) : (
            <ul className="flex list-disc flex-col gap-1 pl-4">
              {analysis.missing_context.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          )}
        </Field>
      </dl>
      <div className="flex flex-col gap-2 rounded-lg border border-dashed border-control bg-sunken/50 p-4">
        <div className="flex items-center gap-2">
          <Lightbulb aria-hidden="true" className="size-4 shrink-0 text-warn" />
          <h3 className="font-mono text-sm font-semibold">Suggested fix · Advisory, not applied</h3>
        </div>
        <p className="whitespace-pre-wrap break-words">{analysis.suggested_fix}</p>
      </div>
    </div>
  );
}
export type InvestigationViewProps = {
  inv: Investigation;
  stepByEventId: Record<string, number>;
  approved: boolean;
  busy: Action | null;
  error: ActionError | null;
  onApprove: (v: boolean) => void;
  onAnalyze: () => void;
  onGenerate: () => void;
  onVerify: () => void;
  onDownload: (test: TestArtifact) => void;
};
/** Presentational Investigation_Panel (Req 6.1 to 6.4). All text is React text or `<pre>`. */
export function InvestigationView(p: InvestigationViewProps) {
  const { analysis, test, verification, replay_enabled, supported_invariant } = p.inv;
  const unsupported = supported_invariant === null;
  const states = stepState(p.inv, p.approved, replay_enabled);
  // The button of the current step is the one primary action (Approve's next action is Generate).
  const primary = (...steps: number[]) =>
    `${steps.some((i) => states[i] === "current") ? BUTTON_PRIMARY : BUTTON} self-start`;
  const errorFor = (action: Action) =>
    p.error?.action === action ? (
      <ErrorState code={p.error.code} message={p.error.message} retry={RETRY[action](p)} />
    ) : null;
  const spin = <Loader2 aria-hidden="true" className="size-4 animate-spin" />;
  return (
    <div className="flex flex-col gap-4">
      <Stepper states={states} />
      <Panel title="Analysis">
        <button
          type="button"
          onClick={p.onAnalyze}
          disabled={p.busy !== null}
          aria-busy={p.busy === "analyze"}
          className={primary(0)}
        >
          {p.busy === "analyze" ? spin : <Sparkles aria-hidden="true" className="size-4" />}
          {p.busy === "analyze" ? "Analyzing…" : "Analyze incident"}
        </button>
        {errorFor("analyze")}
        {analysis ? (
          <AnalysisBody analysis={analysis} stepByEventId={p.stepByEventId} />
        ) : (
          <p className="text-fg-muted">No analysis yet.</p>
        )}
      </Panel>
      <Panel title="Test">
        <div className="flex flex-col gap-1 rounded-md border border-line bg-sunken p-3">
          <span className={`flex items-center gap-1.5 ${EYEBROW}`}>
            <Scale aria-hidden="true" className="size-3.5 shrink-0" />
            Invariant
          </span>
          <p className="text-fg">
            {test?.invariant_text ?? (unsupported ? "None" : INVARIANT_TEXT[supported_invariant])}
          </p>
        </div>
        <label className="flex min-h-11 cursor-pointer items-center gap-2 self-start has-disabled:cursor-not-allowed has-disabled:opacity-60 md:min-h-8">
          <input
            type="checkbox"
            checked={p.approved}
            onChange={(e) => p.onApprove(e.target.checked)}
            disabled={unsupported}
            aria-describedby={unsupported ? "generate-reason" : undefined}
            className={`size-4 accent-brand ${FOCUS}`}
          />
          I approve this invariant
        </label>
        <button
          type="button"
          onClick={p.onGenerate}
          disabled={unsupported || !p.approved || p.busy !== null}
          aria-busy={p.busy === "generate"}
          aria-describedby={unsupported ? "generate-reason" : undefined}
          className={primary(1, 2)}
        >
          {p.busy === "generate" ? spin : <FlaskConical aria-hidden="true" className="size-4" />}
          {p.busy === "generate" ? "Generating…" : "Generate test"}
        </button>
        {unsupported ? (
          <p id="generate-reason" className="text-fg-muted">
            {UNSUPPORTED}
          </p>
        ) : null}
        {errorFor("generate")}
        {test ? (
          <div className="flex flex-col gap-3">
            <dl className={GRID}>
              <Field label="Artifact">
                <span className={HASH}>{test.id}</span>
              </Field>
              <Field label="test_hash">
                <span className={HASH}>{test.test_hash}</span>
              </Field>
              <Field label="fixture_hash">
                <span className={HASH}>{test.fixture_hash}</span>
              </Field>
            </dl>
            <CodeBlock code={test.code} onDownload={() => p.onDownload(test)} />
          </div>
        ) : null}
      </Panel>
      <VerificationPanel
        test={test}
        verification={verification}
        replayEnabled={replay_enabled}
        busy={p.busy === "verify"}
        locked={p.busy !== null}
        current={states[3] === "current"}
        error={errorFor("verify")}
        onVerify={p.onVerify}
      />
    </div>
  );
}
const RETRY: Record<Action, (p: InvestigationViewProps) => () => void> = {
  analyze: (p) => p.onAnalyze,
  generate: (p) => p.onGenerate,
  verify: (p) => p.onVerify,
};
function toError(action: Action, e: ErrorBody["error"]): ActionError {
  return { action, code: e.code, message: e.message };
}
/** Investigation_Panel: analysis, approval and test, verify (Req 6.1 to 6.4, 7.1 to 7.6). */
export function InvestigationPanel({
  incidentId,
  initial,
  stepByEventId,
}: {
  incidentId: string;
  initial: Investigation;
  stepByEventId: Record<string, number>;
}) {
  const [inv, setInv] = useState(initial);
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState<Action | null>(null);
  const [error, setError] = useState<ActionError | null>(null);
  async function run<T>(action: Action, req: Promise<Result<T>>, apply: (d: T) => void) {
    setBusy(action);
    setError(null);
    const r = await req;
    setBusy(null);
    if (r.ok) apply(r.data);
    else setError(toError(action, r.error));
  }
  const onGenerate = () => {
    const req = requestTest(incidentId, approved, inv.supported_invariant);
    // A new artifact never shows an older artifact's verdict (Req 6.1).
    if (req) void run("generate", req, (test) => setInv((s) => ({ ...s, test, verification: null })));
  };
  return (
    <InvestigationView
      inv={inv}
      stepByEventId={stepByEventId}
      approved={approved}
      busy={busy}
      error={error}
      onApprove={setApproved}
      onAnalyze={() => void run("analyze", analyzeIncident(incidentId), (analysis) => setInv((s) => ({ ...s, analysis })))}
      onGenerate={onGenerate}
      onVerify={() => {
        if (inv.test)
          void run("verify", verifyTest(inv.test.id), (verification) => setInv((s) => ({ ...s, verification })));
      }}
      onDownload={download}
    />
  );
}
