import fc from "fast-check";
import { describe, expect, it } from "vitest";
import {
  formatRupiah,
  formatUtc,
  incidentRate,
  relativeTime,
  shortId,
  statusClass,
  triggerBars,
} from "./format";

describe("incidentRate", () => {
  it("examples", () => {
    expect(incidentRate(0, 0)).toBe("—");
    expect(incidentRate(1, 3)).toBe("33.3%");
  });

  // Feature: ui-redesign, Property 1: Incident rate is exact or "—"
  // **Validates: Requirements 2.1**
  it("is exact or a dash", () => {
    fc.assert(
      fc.property(fc.nat(), fc.nat(), (incidents, traces) => {
        expect(incidentRate(incidents, traces)).toBe(
          traces === 0 ? "—" : `${((incidents / traces) * 100).toFixed(1)}%`,
        );
      }),
      { numRuns: 100 },
    );
  });
});

describe("triggerBars", () => {
  // Feature: ui-redesign, Property 2: Trigger bars are complete, sorted and bounded
  // **Validates: Requirements 2.2**
  it("is complete, sorted and bounded", () => {
    fc.assert(
      fc.property(
        fc.record({ exception: fc.nat(), http_5xx: fc.nat(), invariant_violation: fc.nat() }),
        (c) => {
          const { max, bars } = triggerBars(c);
          expect(bars.map((b) => b.key).sort()).toEqual(
            ["exception", "http_5xx", "invariant_violation"],
          );
          for (const b of bars) expect(b.count).toBe(c[b.key]);
          for (let i = 1; i < bars.length; i++) {
            expect(bars[i].count).toBeLessThanOrEqual(bars[i - 1].count);
          }
          expect(max).toBe(Math.max(1, c.exception, c.http_5xx, c.invariant_violation));
          for (const b of bars) expect(b.count).toBeLessThanOrEqual(max);
        },
      ),
      { numRuns: 100 },
    );
  });
});

describe("formatRupiah", () => {
  it("groups thousands", () => {
    expect(formatRupiah(500_000)).toBe("Rp 500,000");
    expect(formatRupiah(350_000)).toBe("Rp 350,000");
    expect(formatRupiah(0)).toBe("Rp 0");
  });
});

describe("formatUtc", () => {
  it("formats ISO timestamps in UTC", () => {
    expect(formatUtc("2026-12-02T10:15:03.120000Z")).toBe("2026-12-02 10:15:03 UTC");
    expect(formatUtc("2026-12-02T17:15:03+07:00")).toBe("2026-12-02 10:15:03 UTC");
  });

  it("returns a dash for null or unparsable input", () => {
    expect(formatUtc(null)).toBe("—");
    expect(formatUtc("not a date")).toBe("—");
  });
});

describe("shortId", () => {
  it("keeps short ids and truncates long ones", () => {
    expect(shortId("9e1f")).toBe("9e1f");
    expect(shortId("9e1f2a3b")).toBe("9e1f2a3b");
    expect(shortId("9e1f2a3b-0000-4000-8000-000000000001")).toBe("9e1f2a3b…");
  });
});

describe("statusClass", () => {
  it("maps 200–599 to their class", () => {
    expect(statusClass(200)).toBe("2xx");
    expect(statusClass(302)).toBe("3xx");
    expect(statusClass(404)).toBe("4xx");
    expect(statusClass(500)).toBe("5xx");
    expect(statusClass(599)).toBe("5xx");
  });

  it("maps null and out-of-range codes to none", () => {
    expect(statusClass(null)).toBe("none");
    expect(statusClass(199)).toBe("none");
    expect(statusClass(600)).toBe("none");
  });
});

describe("relativeTime", () => {
  const now = new Date("2026-12-02T10:00:00Z");
  it.each([
    ["2026-12-02T10:00:00Z", "just now"],
    ["2026-12-02T10:00:30Z", "just now"], // future (clock skew)
    ["2026-12-02T09:59:18Z", "42s ago"],
    ["2026-12-02T09:57:00Z", "3m ago"],
    ["2026-12-02T09:00:01Z", "59m ago"],
    ["2026-12-02T05:00:00Z", "5h ago"],
    ["2026-11-30T09:00:00Z", "2d ago"],
    ["not a date", "—"],
  ])("relativeTime(%s) is %s", (iso, expected) => {
    expect(relativeTime(iso, now)).toBe(expected);
  });
});