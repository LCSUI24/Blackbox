// Static-markup tests (no DOM library in this project): state is passed to InvestigationView.
import { renderToStaticMarkup } from "react-dom/server";
import fc from "fast-check";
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
const { InvestigationPanel, InvestigationView, requestTest, stepState } = await import("@/components/InvestigationPanel");
const { VerdictBanner, assertionBalances, balanceEvidence, failingAssertion } = await import(
  "@/components/VerificationPanel"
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
  supported_invariant: "failed_checkout_keeps_balance",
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

  it("marks Verify unavailable, never current, when replay is disabled", () => {
    const off = { analysis: analysis(), test, verification: null };
    expect(stepState(off, true, false)).toEqual(["done", "done", "done", "unavailable"]);
    expect(stepState({ ...off, test: null }, true, false)).toEqual(["done", "done", "current", "unavailable"]);
    expect(stepState({ ...off, analysis: null, test: null }, false, false)).toEqual([
      "current",
      "pending",
      "pending",
      "unavailable",
    ]);
    // A stored (recorded) verification still counts as done.
    expect(stepState({ ...off, verification }, true, false)).toEqual(["done", "done", "done", "done"]);
    const html = view({ inv: inv({ analysis: analysis(), test, replay_enabled: false }), approved: true });
    expect(html).toContain("Final available stage reached");
    expect(html).toContain("Replay is disabled on this host; Generate is the final available stage");
    expect(html).not.toMatch(/aria-current="step"[^>]*>[^]*?Verify/);
    expect(html).toContain("Verify<span class=\"sr-only\"> (unavailable)</span>");
  });

  it("disables Generate test until approved and sends no request before", async () => {
    expect(button(view(), "Generate test")).toContain(DISABLED);
    expect(button(view({ approved: true }), "Generate test")).not.toContain(DISABLED);
    // The stateful panel starts unapproved.
    const html = renderToStaticMarkup(
      <InvestigationPanel incidentId={INCIDENT} initial={inv()} stepByEventId={{}} />,
    );
    expect(button(html, "Generate test")).toContain(DISABLED);
    expect(html).toContain("I approve this invariant");

    expect(requestTest(INCIDENT, false, "failed_checkout_keeps_balance")).toBeNull();
    expect(generateTest).not.toHaveBeenCalled();
    await requestTest(INCIDENT, true, "failed_checkout_keeps_balance");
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
// Same patterns as e2e/demo-flow.spec.ts VERDICT.
const VERDICT_WORDING = [/verified/i, /\b(bug|issue|it|is|was|been|now)\s+fixed\b/i];
const text = (html: string) => html.replace(/<[^>]+>/g, " ");
/** Markup of the `<section aria-label=name>` up to the next top-level panel. */
function region(html: string, name: string): string {
  const start = html.indexOf(`<section aria-label="${name}"`);
  if (start < 0) throw new Error(`no region ${name}`);
  const next = html.indexOf(`<section aria-label="`, start + 1);
  return name === "Test" ? html.slice(start, next) : html.slice(start);
}
const count = (s: string, sub: string) => s.split(sub).length - 1;
describe("InvestigationPanel redesign (ui-redesign task 7)", () => {
  it("derives the stepper state for all 16 combinations", () => {
    const B = [false, true];
    let n = 0;
    for (const a of B)
      for (const ap of B)
        for (const t of B)
          for (const v of B) {
            n++;
            const s = stepState(
              { analysis: a ? analysis() : null, test: t ? test : null, verification: v ? verification : null },
              ap,
            );
            const done = [a, ap || t, t, v];
            const cur = done.indexOf(false);
            expect(s.map((x) => x === "done")).toEqual(done);
            expect(s.filter((x) => x === "current").length).toBe(cur === -1 ? 0 : 1);
            if (cur !== -1) expect(s[cur]).toBe("current");
            s.forEach((x, i) => {
              if (!done[i] && i !== cur) expect(x).toBe("pending");
            });
          }
    expect(n).toBe(16);
    expect(stepState(inv(), false)).toEqual(["current", "pending", "pending", "pending"]);
    expect(stepState(inv({ analysis: analysis() }), true)).toEqual(["done", "done", "current", "pending"]);
    expect(stepState(inv({ analysis: analysis(), test, verification }), false)).toEqual([
      "done",
      "done",
      "done",
      "done",
    ]);
  });
  it("shows the step position in the progress list", () => {
    const html = view();
    expect(html).toContain(`aria-label="Investigation progress"`);
    expect(html).toContain("Step 1 of 4");
    expect(view({ inv: inv({ analysis: analysis(), test }) })).toContain("Step 4 of 4");
  });
  it("tones the verdict banner by verdict; only VERIFIED is ok with ShieldCheck", () => {
    const html = (verdict: Verification["verdict"]) =>
      renderToStaticMarkup(<VerdictBanner verification={{ ...verification, verdict }} />);
    const ok = /\b(text|bg|border)-ok\b/;
    expect(html("VERIFIED")).toMatch(ok);
    expect(html("VERIFIED")).toContain("lucide-shield-check");
    expect(html("NOT_VERIFIED")).toContain("border-incident");
    expect(html("INCONCLUSIVE")).toContain("border-warn");
    for (const v of ["NOT_VERIFIED", "INCONCLUSIVE"] as const) {
      expect(html(v)).not.toMatch(ok);
      expect(html(v)).not.toContain("shield-check");
    }
    const b = html("VERIFIED");
    expect(count(b, verification.scope)).toBe(1);
    expect(count(b, `Applies to artifact ${ART}`)).toBe(1);
    expect(count(b, H("a"))).toBe(1);
    expect(count(b, H("b"))).toBe(1);
  });
  it("contains no verdict wording in any state without a verification", () => {
    const errors = [null, { action: "verify" as const, code: "replay_busy", message: "Replay busy" }];
    for (const a of [null, analysis(), analysis({ source: "llm" })])
      for (const t of [null, test])
        for (const approved of [false, true])
          for (const replay_enabled of [false, true])
            for (const busy of [null, "analyze", "generate", "verify"] as const)
              for (const error of errors) {
                const s = text(view({ inv: inv({ analysis: a, test: t, replay_enabled }), approved, busy, error }));
                for (const re of VERDICT_WORDING) expect(s).not.toMatch(re);
              }
  });
  it("keeps one <pre> and two hash <dd>s in Test, and each hash and Verified once in Verify", () => {
    const html = view({ inv: inv({ test, verification }) });
    const t = region(html, "Test");
    expect(count(t, "<pre")).toBe(1);
    expect(t.match(/<dd[^>]*><span[^>]*>[0-9a-f]{64}<\/span><\/dd>/g)).toHaveLength(2);
    const v = region(html, "Verify");
    expect(count(v, H("a"))).toBe(1);
    expect(count(v, H("b"))).toBe(1);
    expect(count(v, ">Verified<")).toBe(1);
    expect(v).toContain(`aria-label="Buggy run"`);
    expect(v).toContain(`aria-label="Fixed run"`);
    expect(v).toContain("pytest · buggy");
  });
});
// Same shape as tests/unit/test_checkout_v1.py NATIVE_TB (pytest --tb=native in the sandbox).
const NATIVE_TB = `F                                                                        [100%]
================================== FAILURES ===================================
______________________ test_failed_checkout_keeps_balance ______________________
Traceback (most recent call last):
  File "/tmp/w/test_checkout_v1.py", line 30, in test_failed_checkout_keeps_balance
    assert db.read_balance(db.SEED_USER_ID) == INITIAL_BALANCE
AssertionError: assert 350000 == 500000
 +  where 350000 = <function read_balance at 0x7f>('00000000-0000-0000-0000-000000000001')
=========================== short test summary info ============================
FAILED test_checkout_v1.py::test_failed_checkout_keeps_balance - AssertionError
1 failed in 0.41s
`;
describe("verify polish", () => {
  it("extracts the failing assertion line from real output, null when absent", () => {
    expect(failingAssertion(NATIVE_TB)).toBe("AssertionError: assert 350000 == 500000");
    expect(failingAssertion("E       AssertionError: assert 1 == 2\n")).toBe("AssertionError: assert 1 == 2");
    expect(failingAssertion("1 passed in 0.30s\n")).toBeNull();
    expect(failingAssertion("")).toBeNull();
  });
  it("shows the failing assertion strip only on a run whose output has one", () => {
    const v = { ...verification, buggy: run("buggy", "FAIL_EXPECTED", NATIVE_TB) };
    const html = view({ inv: inv({ test, verification: v }) });
    expect(count(html, "Failing assertion")).toBe(1);
    expect(region(html, "Buggy run")).toContain(">AssertionError: assert 350000 == 500000</code>");
    expect(count(region(html, "Verify"), ">Verified<")).toBe(1);
  });
  it("makes the verdict label the banner headline", () => {
    const b = renderToStaticMarkup(<VerdictBanner verification={verification} />);
    expect(b).toMatch(/<h3 class="[^"]*text-2xl[^"]*text-ok[^"]*">Verified<\/h3>/);
    const nv = renderToStaticMarkup(<VerdictBanner verification={{ ...verification, verdict: "NOT_VERIFIED" }} />);
    expect(nv).toMatch(/<h3 class="[^"]*text-incident[^"]*">Not verified<\/h3>/);
  });
});
describe("visual-redesign investigation and verification", () => {
  it("shows the confidence level, distinct source modes and evidence cards with 1-based steps", () => {
    const rules = view({ inv: inv({ analysis: analysis() }) });
    expect(rules).toContain("Step 4"); // internal step 3 → Display_Step 4, link keeps ?step=3
    expect(rules).toContain("(3 of 3)");
    expect(rules).toContain("lucide-list-checks");
    expect(rules).not.toContain("border-info");
    const ai = view({ inv: inv({ analysis: analysis({ source: "llm", confidence: "low" }) }) });
    expect(ai).toContain("lucide-sparkles");
    expect(ai).toContain("border-info");
    expect(ai).toContain("(1 of 3)");
  });
  it("frames the code with a file tab and a non-selectable, aria-hidden gutter", () => {
    const t = region(view({ inv: inv({ test: { ...test, code: "a = 1\nb = 2\nc = 3\n" } }) }), "Test");
    expect(t).toContain("test_checkout_v1.py");
    expect(t).toMatch(/<div aria-hidden="true" class="[^"]*select-none[^"]*"><div>1<\/div><div>2<\/div><div>3<\/div><\/div>/);
    expect(count(t, "<pre")).toBe(1);
  });
  it("shows balances only from evidence and the raw output collapsed", () => {
    const real = view({ inv: inv({ test, verification: { ...verification, buggy: run("buggy", "FAIL_EXPECTED", NATIVE_TB) } }) });
    const v = region(real, "Verify");
    expect(v).toContain("Rp 500,000");
    expect(v).toContain("Rp 350,000");
    expect(v).toContain("Assertion held (balance == expected)");
    expect(v).toMatch(/<details[^>]*>.*Raw output.*<pre/);
    expect(count(v, "Not available")).toBe(0);
    // No assertion in the output and a failing fixed run: both values are "Not available".
    const none = region(
      view({ inv: inv({ test, verification: { ...verification, fixed: run("fixed", "INCONCLUSIVE") } }) }),
      "Verify",
    );
    expect(count(none, "Not available")).toBe(2);
    expect(none).not.toContain("Assertion held");
  });
  // Feature: visual-redesign, Property 6: Balances come only from real evidence
  // **Validates: Requirements 7.2, 7.3**
  it("Property 6: parses assert <int> == <int> iff present; actual shown only when expected matches", () => {
    const noise = fc.array(fc.string({ unit: fc.constantFrom(..."abc xyz:()_E[]%.".split("")), maxLength: 20 }), {
      maxLength: 5,
    });
    const int = fc.integer({ min: -1_000_000_000, max: 1_000_000_000 });
    fc.assert(
      fc.property(noise, fc.option(fc.tuple(int, int), { nil: null }), int, fc.boolean(), (lines, pair, fx, same) => {
        const out = pair ? [...lines, `AssertionError: assert ${pair[0]} == ${pair[1]}`] : lines;
        const got = assertionBalances(out.join("\n"));
        expect(got).toEqual(pair ? { actual: pair[0], expected: pair[1] } : null);
        const initial = pair && same ? pair[1] : fx;
        const ev = balanceEvidence(
          { ...test, fixture: { ...test.fixture, initial_balance: initial } },
          { ...verification, buggy: run("buggy", "FAIL_EXPECTED", out.join("\n")) },
        );
        expect(ev.expected).toBe(initial);
        expect(ev.buggyActual).toBe(pair && pair[1] === initial ? pair[0] : null);
      }),
      { numRuns: 100 },
    );
    // A missing fixture value or another artifact's verification never yields a balance.
    const tb = { ...verification, buggy: run("buggy", "FAIL_EXPECTED", NATIVE_TB) };
    expect(balanceEvidence(null, tb)).toMatchObject({ expected: null, buggyActual: null });
    expect(balanceEvidence({ ...test, id: "other" }, tb)).toMatchObject({ expected: null, buggyActual: null });
    expect(balanceEvidence(test, tb)).toEqual({ expected: 500000, buggyActual: 350000, fixedHeld: true });
  });
});
describe("business-invariant-engine 7.1", () => {
  const DEBIT_ASSERTION = "AssertionError: assert 200000 == (500000 - 150000)"; // recorded in task 3.2
  const debitTest: TestArtifact = {
    ...test,
    invariant_id: "checkout_debits_once",
    invariant_text: "A successful checkout debits the balance once, by the order amount",
  };
  const debitRun = { ...verification, buggy: run("buggy", "FAIL_EXPECTED", `x\n${DEBIT_ASSERTION}\n`) };

  beforeEach(() => vi.mocked(generateTest).mockClear());

  it("sends the incident's supported_invariant on generate", async () => {
    await requestTest(INCIDENT, true, "checkout_debits_once");
    expect(generateTest).toHaveBeenCalledExactlyOnceWith(INCIDENT, { invariant_id: "checkout_debits_once", approved: true });
    expect(view({ inv: inv({ supported_invariant: "checkout_debits_once" }) })).toContain(debitTest.invariant_text);
  });

  it("disables Approve and Generate with a reason when no invariant is supported", () => {
    const html = view({ inv: inv({ supported_invariant: null }), approved: true });
    expect(button(html, "Generate test")).toContain(DISABLED);
    expect(html).toMatch(/<input type="checkbox"[^>]*disabled=""/);
    expect(html).toContain("Replay not supported for this invariant");
    expect(requestTest(INCIDENT, true, null)).toBeNull();
    expect(generateTest).not.toHaveBeenCalled();
    expect(view()).not.toContain("Replay not supported");
  });

  it("parses the debit assertion and gives balances per invariant", () => {
    expect(assertionBalances(DEBIT_ASSERTION)).toEqual({ actual: 200000, expected: 350000 });
    expect(balanceEvidence(debitTest, debitRun)).toEqual({ expected: 350000, buggyActual: 200000, fixedHeld: true });
    expect(region(view({ inv: inv({ test: debitTest, verification: debitRun }) }), "Verify")).toContain(
      "Balance after the successful checkout",
    );
    // Failed-checkout artifact against the debit line: expected 500000 ≠ parsed 350000.
    expect(balanceEvidence(test, debitRun).buggyActual).toBeNull();
    expect(balanceEvidence({ ...debitTest, id: "other" }, debitRun)).toMatchObject({ expected: null, buggyActual: null });
    const unknown = { ...debitTest, invariant_id: "other" } as unknown as TestArtifact;
    expect(balanceEvidence(unknown, debitRun)).toMatchObject({ expected: null, buggyActual: null });
    const mismatch = { ...debitRun, buggy: run("buggy", "FAIL_EXPECTED", "AssertionError: assert 200000 == (500000 - 1)") };
    expect(balanceEvidence(debitTest, mismatch)).toMatchObject({ expected: 350000, buggyActual: null });
  });

  it("labels an HTTP 200 invariant incident in the header", async () => {
    const { IncidentHeader } = await import("@/components/IncidentHeader");
    const trace = {
      id: "t",
      started_at: null,
      ended_at: null,
      last_received_at: "2026-12-01T10:00:00Z",
      status: 200,
      completeness: "complete" as const,
      anomalies: [],
      out_of_order_count: 0,
      event_count: 6,
      incident_id: INCIDENT,
      method: "POST",
      route: "/checkout",
      status_code: 200,
      duration_ms: 12,
    };
    const incident = {
      id: INCIDENT,
      trace_id: "t",
      status: "OPEN" as const,
      trigger: "invariant_violation" as const,
      invariant_id: "checkout_debits_once",
      opened_at: "2026-12-01T10:00:00Z",
      last_seen_at: "2026-12-01T10:00:00Z",
      method: "POST",
      route: "/checkout",
      status_code: 200,
      completeness: "complete" as const,
    };
    expect(renderToStaticMarkup(<IncidentHeader trace={trace} incident={incident} />)).toContain(
      "HTTP 200 · Business invariant violated",
    );
    const failed = { ...incident, trigger: "http_5xx" as const };
    expect(
      renderToStaticMarkup(<IncidentHeader trace={{ ...trace, status: 500, status_code: 500 }} incident={failed} />),
    ).not.toContain("Business invariant violated");
  });
});
