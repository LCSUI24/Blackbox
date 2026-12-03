"use client";

import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Download, FlaskConical, Play, Sparkles } from "lucide-react";
import { ErrorState } from "@/components/ErrorState";
import { StatusBadge } from "@/components/StatusBadge";
import { analyzeIncident, generateTest, verifyTest } from "@/lib/bff";
import { formatUtc } from "@/lib/format";
import type { ErrorBody, Investigation, Result, Run, TestArtifact } from "@/lib/types";

// The only invariant the API accepts in P0 (checkout_v1); text matches the API's invariant_text.
const INVARIANT_ID = "failed_checkout_keeps_balance";
const INVARIANT_TEXT = "A failed checkout leaves balance and order count unchanged";

const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand";
const BUTTON = `inline-flex items-center gap-2 self-start rounded-md border border-control bg-raised px-3 py-1.5 transition-colors duration-150 hover:bg-surface disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS}`;
const HASH = "break-all font-mono text-[13px]";

export type Action = "analyze" | "generate" | "verify";
export type ActionError = { action: Action; code: string; message: string };

/** Sends the generate request only when the invariant is approved (Req 6.4). */
export function requestTest(incidentId: string, approved: boolean): Promise<Result<TestArtifact>> | null {
  return approved ? generateTest(incidentId, { invariant_id: INVARIANT_ID, approved: true }) : null;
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

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-3 rounded-md border border-line bg-surface p-4">
      <h2 className="font-mono text-sm font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-fg-muted">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  );
}

const GRID = "grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-[max-content_1fr]";

function RunCard({ title, run }: { title: string; run: Run }) {
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-3 rounded-md border border-line bg-canvas p-3">
      <h3 className="flex items-center gap-2 font-mono text-sm font-semibold">
        {title} <StatusBadge kind="outcome" value={run.outcome} />
      </h3>
      <dl className={GRID}>
        <Field label="Reported variant">
          <span className="font-mono">{run.variant ?? "none"}</span>
        </Field>
        <Field label="Status">
          <span className="font-mono">{run.status}</span>
        </Field>
        <Field label="Exit code">
          <span className="font-mono tabular-nums">{run.exit_code ?? "—"}</span>
        </Field>
        <Field label="Duration">
          <span className="font-mono tabular-nums">
            {run.duration_ms === null ? "—" : `${run.duration_ms} ms`}
          </span>
        </Field>
        <Field label="code_sha256 buggy">
          <span className={HASH}>{run.code_sha256?.buggy ?? "—"}</span>
        </Field>
        <Field label="code_sha256 fixed">
          <span className={HASH}>{run.code_sha256?.fixed ?? "—"}</span>
        </Field>
      </dl>
      <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-md bg-raised p-2 font-mono text-[13px]">
        {run.output || "(no output)"}
      </pre>
    </section>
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

/** Presentational Investigation_Panel (Req 6.2 to 6.8). All text is React text or `<pre>`. */
export function InvestigationView(p: InvestigationViewProps) {
  const { analysis, test, verification, replay_enabled } = p.inv;
  const errorFor = (action: Action) =>
    p.error?.action === action ? (
      <ErrorState code={p.error.code} message={p.error.message} retry={RETRY[action](p)} />
    ) : null;
  const verifyReason = !replay_enabled
    ? "Replay is disabled on this host"
    : test === null
      ? "Generate a test first"
      : null;

  return (
    <div className="flex flex-col gap-4">
      <Section title="Analysis">
        <button
          type="button"
          onClick={p.onAnalyze}
          disabled={p.busy !== null}
          aria-busy={p.busy === "analyze"}
          className={BUTTON}
        >
          <Sparkles aria-hidden="true" className="size-4" />
          {p.busy === "analyze" ? "Analyzing…" : "Analyze incident"}
        </button>
        {errorFor("analyze")}
        {analysis ? (
          <div className="flex flex-col gap-3">
            <h3 className="font-mono text-sm font-semibold">
              Hypothesis (evidence-based, not a confirmed diagnosis)
            </h3>
            <p className="whitespace-pre-wrap break-words">{analysis.root_cause}</p>
            <dl className={GRID}>
              <Field label="Source">{analysis.source === "llm" ? "AI" : "Rule-based fallback"}</Field>
              <Field label="Confidence">{analysis.confidence}</Field>
              <Field label="Evidence">
                <ul className="flex flex-col gap-1">
                  {analysis.evidence_event_ids.map((eid) => {
                    const step = p.stepByEventId[eid];
                    return (
                      <li key={eid} className={HASH}>
                        {step === undefined ? (
                          eid
                        ) : (
                          <Link href={`?step=${step}`} className={`text-brand underline ${FOCUS}`}>
                            {eid}
                          </Link>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </Field>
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
            <h3 className="font-mono text-sm font-semibold">Suggested fix · Advisory, not applied</h3>
            <p className="whitespace-pre-wrap break-words">{analysis.suggested_fix}</p>
          </div>
        ) : (
          <p className="text-fg-muted">No analysis yet.</p>
        )}
      </Section>

      <Section title="Test">
        <p>
          Invariant: <span className="text-fg">{test?.invariant_text ?? INVARIANT_TEXT}</span>
        </p>
        <label className="flex cursor-pointer items-center gap-2 self-start">
          <input
            type="checkbox"
            checked={p.approved}
            onChange={(e) => p.onApprove(e.target.checked)}
            className={`accent-brand ${FOCUS}`}
          />
          I approve this invariant
        </label>
        <button
          type="button"
          onClick={p.onGenerate}
          disabled={!p.approved || p.busy !== null}
          aria-busy={p.busy === "generate"}
          className={BUTTON}
        >
          <FlaskConical aria-hidden="true" className="size-4" />
          {p.busy === "generate" ? "Generating…" : "Generate test"}
        </button>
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
            <pre className="max-h-96 overflow-auto rounded-md bg-raised p-2 font-mono text-[13px]">
              {test.code}
            </pre>
            <button type="button" onClick={() => p.onDownload(test)} className={BUTTON}>
              <Download aria-hidden="true" className="size-4" />
              Download
            </button>
          </div>
        ) : null}
      </Section>

      <Section title="Verify">
        <button
          type="button"
          onClick={p.onVerify}
          disabled={verifyReason !== null || p.busy !== null}
          aria-busy={p.busy === "verify"}
          aria-describedby={verifyReason ? "verify-reason" : undefined}
          className={BUTTON}
        >
          <Play aria-hidden="true" className="size-4" />
          {p.busy === "verify" ? "Verifying… (up to 90 s)" : "Reproduce & verify"}
        </button>
        {verifyReason ? (
          <p id="verify-reason" className="text-fg-muted">
            {verifyReason}
          </p>
        ) : null}
        {errorFor("verify")}
        {verification ? (
          <div className="flex flex-col gap-3">
            {replay_enabled ? null : (
              <p className="text-fg-muted">Recorded run · {formatUtc(verification.finished_at)}</p>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge kind="verdict" value={verification.verdict} />
              <span className="text-fg-muted">{verification.scope}</span>
            </div>
            <dl className={GRID}>
              <Field label="Artifact">
                <span className={HASH}>Applies to artifact {verification.test_artifact_id}</span>
              </Field>
              <Field label="test_hash">
                <span className={HASH}>{verification.test_hash}</span>
              </Field>
              <Field label="fixture_hash">
                <span className={HASH}>{verification.fixture_hash}</span>
              </Field>
            </dl>
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              <RunCard title="Buggy run" run={verification.buggy} />
              <RunCard title="Fixed run" run={verification.fixed} />
            </div>
          </div>
        ) : null}
      </Section>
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

/** Investigation_Panel: analysis, approval and test, verify (Req 6.2 to 6.8). */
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
    const req = requestTest(incidentId, approved);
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
