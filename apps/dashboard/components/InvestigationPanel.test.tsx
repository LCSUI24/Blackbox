// Static-markup tests (no DOM library in this project): state is passed to InvestigationView.
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { StatusBadge } from "@/components/StatusBadge";
import type { Analysis, Investigation, Run, TestArtifact, Verification } from "@/lib/types";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => {} }) }));
vi.mock("@/lib/bff", () => ({
  analyzeIncident: vi.fn(),
  generateTest: vi.fn(() => Promise.resolve({ ok: true, data: {} })),
  verifyTest: vi.fn(),
}));

const { generateTest } = await import("@/lib/bff");
const { InvestigationPanel, InvestigationView, requestTest } = await import(
  "@/components/InvestigationPanel"
);
type ViewProps = Parameters<typeof InvestigationView>[0];

const INCIDENT = "11111111-1111-1111-1111-111111111111";
const EV_KNOWN = "22222222-2222-2222-2222-222222222222";
const EV_UNKNOWN = "33333333-3333-3333-3333-333333333333";
const ART = "44444444-4444-4444-4444-444444444444";
const H = (c: string) => c.repeat(64);
const XSS = "<script>alert(1)</script>";

const analysis = (over: Partial<Analysis> = {}): Analysis => ({
  id: "a",
  incident_id: INCIDENT,
  root_cause: "Hypothesis: non-atomic debit.",
  evidence_event_ids: [EV_KNOWN, EV_UNKNOWN],
  confidence: "high",
  missing_context: [],
  suggested_fix: "Use one transaction.",
  source: "rules",
  llm_attempted: false,
  created_at: "2026-12-01T10:00:00Z",
  ...over,
});

const test: TestArtifact = {
  id: ART,
  incident_id: INCIDENT,
  adapter: "checkout_v1",
  invariant_id: "failed_checkout_keeps_balance",
  invariant_text: "A failed checkout leaves balance and order count unchanged",
  fixture: { amount: 150000, initial_balance: 500000, initial_orders: 0 },
  code: "def test_x(): ...",
  test_hash: H("a"),
  fixture_hash: H("b"),
  created_at: "2026-12-01T10:01:00Z",
};

const run = (variant: string, outcome: Run["outcome"], output = ""): Run => ({
  variant,
  status: "ran",
  exit_code: outcome === "PASS" ? 0 : 1,
  duration_ms: 812,
  test_hash: H("a"),
  fixture_hash: H("b"),
  code_sha256: { buggy: H("c"), fixed: H("d") },
  failing_line: null,
  output,
  outcome,
});

const verification: Verification = {
  id: "v",
  test_artifact_id: ART,
  test_hash: H("a"),
  fixture_hash: H("b"),
  verdict: "VERIFIED",
  scope: "applies only to this test, fixture and bundled code versions",
  buggy: run("buggy", "FAIL_EXPECTED", XSS),
  fixed: run("fixed", "PASS"),
  started_at: "2026-12-01T10:02:00Z",
  finished_at: "2026-12-01T10:02:03Z",
};

const inv = (over: Partial<Investigation> = {}): Investigation => ({
  analysis: null,
  test: null,
  verification: null,
  replay_enabled: true,
  ...over,
});

const noop = () => {};
const view = (over: Partial<ViewProps> = {}) =>
  renderToStaticMarkup(
    <InvestigationView
      inv={inv()}
      stepByEventId={{ [EV_KNOWN]: 3 }}
      approved={false}
      busy={null}
      error={null}
      onApprove={noop}
      onAnalyze={noop}
      onGenerate={noop}
      onVerify={noop}
      onDownload={noop}
      {...over}
    />,
  );

// The attribute, not the `disabled:` Tailwind variants in the class list.
const DISABLED = ` disabled=""`;

/** The opening tag of the first <button> whose text contains `label`. */
function button(html: string, label: string): string {
  const m = [...html.matchAll(/<button[^>]*>.*?<\/button>/g)].find((b) => b[0].includes(label));
  if (!m) throw new Error(`no button ${label}`);
  return m[0].slice(0, m[0].indexOf(">") + 1);
}

describe("InvestigationPanel", () => {
  beforeEach(() => vi.mocked(generateTest).mockClear());

  it("disables Generate test until approved and sends no request before", async () => {
    expect(button(view(), "Generate test")).toContain(DISABLED);
    expect(button(view({ approved: true }), "Generate test")).not.toContain(DISABLED);
    // The stateful panel starts unapproved.
    const html = renderToStaticMarkup(
      <InvestigationPanel incidentId={INCIDENT} initial={inv()} stepByEventId={{}} />,
    );
    expect(button(html, "Generate test")).toContain(DISABLED);
    expect(html).toContain("I approve this invariant");

    expect(requestTest(INCIDENT, false)).toBeNull();
    expect(generateTest).not.toHaveBeenCalled();
    await requestTest(INCIDENT, true);
    expect(generateTest).toHaveBeenCalledExactlyOnceWith(INCIDENT, {
      invariant_id: "failed_checkout_keeps_balance",
      approved: true,
    });
  });

  it("shows the analysis as an advisory hypothesis with its source label", () => {
    const html = view({ inv: inv({ analysis: analysis() }) });
    expect(html).toContain("Hypothesis (evidence-based, not a confirmed diagnosis)");
    expect(html).toContain("Rule-based fallback");
    expect(html).toContain("Advisory, not applied");
    expect(html).not.toMatch(/the cause is/i);
    expect(view({ inv: inv({ analysis: analysis({ source: "llm" }) }) })).toContain(">AI<");
  });

  it("links known evidence ids to ?step=N and leaves unknown ids as plain text", () => {
    const html = view({ inv: inv({ analysis: analysis() }) });
    expect(html).toContain(`href="?step=3"`);
    expect(html).toMatch(new RegExp(`<a [^>]*href="\\?step=3"[^>]*>${EV_KNOWN}</a>`));
    expect(html).toContain(`<li class="break-all font-mono text-[13px]">${EV_UNKNOWN}</li>`);
  });

  it("shows the verdict with artifact id, hashes and both code fingerprints", () => {
    const html = view({ inv: inv({ test, verification }) });
    expect(html).toContain(`Applies to artifact ${ART}`);
    expect(html).toContain(H("a"));
    expect(html).toContain(H("b"));
    expect(html).toContain(H("c"));
    expect(html).toContain(H("d"));
    expect(html).toContain("Verified");
    expect(html).toContain("Failed as expected");
    expect(html).toContain("Passed");
    expect(html).toContain("buggy");
    expect(html).toContain("fixed");
    expect(html).toContain("Download");
    expect(html).not.toContain("Recorded run");
  });

  it("disables verify with a reason and labels a recorded run when replay is off", () => {
    const html = view({ inv: inv({ test, verification, replay_enabled: false }) });
    expect(button(html, "Reproduce &amp; verify")).toContain(DISABLED);
    expect(html).toContain("Replay is disabled on this host");
    expect(html).toContain("Recorded run · 2026-12-01 10:02:03 UTC");
  });

  it("renders <script> in root cause and output as text", () => {
    const html = view({ inv: inv({ analysis: analysis({ root_cause: XSS }), test, verification }) });
    expect(html).not.toContain("<script>");
    expect(html.split("&lt;script&gt;alert(1)&lt;/script&gt;").length - 1).toBe(2);
  });

  it("gives verdict and outcome badges text labels", () => {
    const cases = [
      [<StatusBadge key="v1" kind="verdict" value="VERIFIED" />, "Verified"],
      [<StatusBadge key="v2" kind="verdict" value="NOT_VERIFIED" />, "Not verified"],
      [<StatusBadge key="v3" kind="verdict" value="INCONCLUSIVE" />, "Inconclusive"],
      [<StatusBadge key="o1" kind="outcome" value="FAIL_EXPECTED" />, "Failed as expected"],
      [<StatusBadge key="o2" kind="outcome" value="PASS" />, "Passed"],
      [<StatusBadge key="o3" kind="outcome" value="INCONCLUSIVE" />, "Inconclusive"],
    ] as const;
    for (const [el, label] of cases) {
      expect(renderToStaticMarkup(el)).toContain(`<span>${label}</span>`);
    }
  });

  it("marks the running action aria-busy with its loading text", () => {
    const html = view({ inv: inv({ test }), busy: "verify" });
    expect(button(html, "Verifying… (up to 90 s)")).toContain(`aria-busy="true"`);
    expect(button(html, "Analyze incident")).toContain(`aria-busy="false"`);
    expect(button(html, "Analyze incident")).toContain(DISABLED);
    expect(button(view({ busy: "analyze" }), "Analyzing…")).toContain(`aria-busy="true"`);
  });

  it("shows the error code and message on failure", () => {
    const html = view({
      inv: inv({ test }),
      error: { action: "generate", code: "insufficient_evidence", message: "Not enough evidence" },
    });
    expect(html).toContain("insufficient_evidence");
    expect(html).toContain("Not enough evidence");
    expect(html).toContain(`role="alert"`);
  });
});
