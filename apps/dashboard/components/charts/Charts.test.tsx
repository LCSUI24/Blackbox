// Static-markup tests (no DOM library): empty → EmptyChart text and no SVG; data → summary + hidden table.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  AreaTrend,
  LatencyLines,
  RateDonut,
  StatusBars,
  VerdictDonut,
  statusBars,
} from "@/components/charts/Charts";
import type { StatusClassCounts } from "@/lib/types";

const T0 = "2026-12-02T10:00:00Z";
const T1 = "2026-12-02T11:00:00Z";
const ZERO_STATUS: StatusClassCounts = { "1xx": 0, "2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, none: 0 };
const html = (el: React.ReactElement) => renderToStaticMarkup(el);

describe("empty charts", () => {
  it.each([
    ["AreaTrend []", <AreaTrend key="a" data={[]} label="Requests" />, "No requests recorded in this range"],
    [
      "AreaTrend all-zero",
      <AreaTrend key="b" data={[{ t: T0, count: 0 }, { t: T1, count: 0 }]} label="Incidents" empty="No incidents recorded in this range" />,
      "No incidents recorded in this range",
    ],
    ["LatencyLines", <LatencyLines key="c" data={[{ t: T0, p50: null, p95: null, count: 0 }]} />, "No latency recorded in this range"],
    ["StatusBars", <StatusBars key="d" counts={ZERO_STATUS} />, "No requests recorded in this range"],
    [
      "VerdictDonut",
      <VerdictDonut key="e" counts={{ VERIFIED: 0, NOT_VERIFIED: 0, INCONCLUSIVE: 0 }} />,
      "No verifications recorded in this range",
    ],
    ["RateDonut", <RateDonut key="f" incidents={0} traces={0} />, "No requests recorded in this range"],
  ])("%s renders its empty text and no chart", (_, el, text) => {
    const out = html(el);
    expect(out).toContain(text);
    expect(out).not.toContain("<svg");
    expect(out).not.toContain('role="img"');
  });
});

describe("charts with data", () => {
  it("AreaTrend summarizes total and peak", () => {
    const out = html(<AreaTrend data={[{ t: T0, count: 3 }, { t: T1, count: 7 }]} label="Requests" />);
    expect(out).toContain('role="img"');
    expect(out).toContain("Requests: 10 total across 2 buckets, peak 7 at 11:00 UTC.");
    expect(out).toMatch(/<div class="sr-only"><table>.*<th scope="row">10:00<\/th><td>3<\/td>/);
  });

  it("LatencyLines lists p50 / p95 per bucket with requests", () => {
    const out = html(
      <LatencyLines data={[{ t: T0, p50: 12.4, p95: 80, count: 4 }, { t: T1, p50: null, p95: null, count: 0 }]} />,
    );
    expect(out).toContain("Latency over 1 buckets with requests: highest p50 12 ms, highest p95 80 ms.");
    expect(out).toContain("<td>12 ms / 80 ms</td>");
    expect(out).not.toContain("11:00");
  });

  it("StatusBars sorts desc, drops zeros and labels none", () => {
    const counts = { ...ZERO_STATUS, "2xx": 5, "5xx": 9, none: 1 };
    expect(statusBars(counts).map((b) => b.key)).toEqual(["5xx", "2xx", "none"]);
    const out = html(<StatusBars counts={counts} />);
    expect(out).toContain("Status classes across 15 requests: 5xx 9, 2xx 5, No recorded status 1.");
    expect(out).toContain("<th scope=\"row\">5xx</th><td>9 (60.0%)</td>");
  });

  it("VerdictDonut summarizes non-zero verdicts", () => {
    const out = html(<VerdictDonut counts={{ VERIFIED: 3, NOT_VERIFIED: 1, INCONCLUSIVE: 0 }} />);
    expect(out).toContain("4 verifications: Verified 3, Not verified 1.");
    expect(out).toContain("<td>3 (75.0%)</td>");
    expect(out).not.toContain("Inconclusive");
  });

  it("RateDonut reports the incident rate", () => {
    const out = html(<RateDonut incidents={1} traces={4} />);
    expect(out).toContain("Incident rate 25.0%: 1 of 4 traces opened an incident.");
    expect(out).toContain("<td>3 (75.0%)</td>");
  });
});
