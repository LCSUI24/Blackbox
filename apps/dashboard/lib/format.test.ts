import { describe, expect, it } from "vitest";
import { formatRupiah, formatUtc, shortId, statusClass } from "./format";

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
