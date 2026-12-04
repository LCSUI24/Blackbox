import { isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { InvariantEvidence } from "@/components/InvariantEvidence";
import type { InvariantResult } from "@/lib/invariants";

const r = (over: Partial<InvariantResult> = {}): InvariantResult => ({
  eventId: "e1",
  step: 4,
  invariantId: "checkout_debits_once",
  result: "VIOLATED",
  expected: 350000,
  actual: 200000,
  difference: -150000,
  snapshotStep: 2,
  ...over,
});
const html = (results: InvariantResult[]) => renderToStaticMarkup(<InvariantEvidence results={results} onSelect={() => {}} />);

/** First element in the rendered tree whose type is `tag` (InvariantEvidence uses no hooks, so it can be called). */
function find(node: ReactNode, tag: string): ReactElement<{ onClick?: () => void; children?: ReactNode }> | null {
  if (Array.isArray(node)) {
    for (const c of node) {
      const f = find(c, tag);
      if (f) return f;
    }
    return null;
  }
  if (!isValidElement<{ children?: ReactNode }>(node)) return null;
  if (node.type === tag) return node;
  if (typeof node.type === "function") return find((node.type as (p: unknown) => ReactNode)(node.props), tag);
  return find(node.props.children, tag);
}

describe("InvariantEvidence", () => {
  it("labels each outcome and shows expected, actual and difference", () => {
    const v = html([r()]);
    expect(v).toContain("Violated");
    expect(v).toContain("350,000");
    expect(v).toContain("200,000");
    expect(v).toContain("−150,000");
    expect(html([r({ result: "PASS", actual: 350000, difference: 0 })])).toContain("Passed");
  });

  it("shows no difference for missing values and no violation callout for insufficient evidence", () => {
    const missing = html([r({ actual: null, difference: null })]);
    expect(missing).toContain("—");
    expect(missing).not.toContain("Difference");
    const ins = html([r({ result: "INSUFFICIENT_EVIDENCE", expected: null, actual: null, difference: null })]);
    expect(ins).toContain("Insufficient evidence");
    expect(ins).not.toContain("Violated");
    expect(ins).not.toContain("border-incident");
    expect(ins).not.toContain("Difference");
  });

  it("selects the parent snapshot with 'Snapshot at step N'", () => {
    const onSelect = vi.fn();
    const btn = find(InvariantEvidence({ results: [r()], onSelect }), "button");
    expect(renderToStaticMarkup(btn as ReactElement)).toContain("Snapshot at step 3");
    btn?.props.onClick?.();
    expect(onSelect).toHaveBeenCalledExactlyOnceWith(2);
    expect(html([r({ snapshotStep: null })])).not.toContain("Snapshot at step");
  });

  it("renders a <script> string as text", () => {
    const v = html([r({ invariantId: "<script>alert(1)</script>" })]);
    expect(v).not.toContain("<script>");
    expect(v).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
  });
});
