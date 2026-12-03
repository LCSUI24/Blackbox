import { describe, expect, it } from "vitest";
import { ANOMALY_TEXT, explainAnomaly } from "./anomalies";

describe("explainAnomaly", () => {
  it("returns the exact Req 12.7 texts", () => {
    expect(ANOMALY_TEXT).toEqual({
      missing_start: "the request start event was not received",
      missing_end: "the request end event was not received",
      sequence_gap: "one or more events between the first and last are missing",
      duplicate_sequence: "two different events share a sequence number",
      missing_parent: "an event references a parent event that was not received",
    });
    for (const [code, text] of Object.entries(ANOMALY_TEXT)) {
      expect(explainAnomaly(code)).toBe(text);
    }
  });

  it("labels unknown codes, including inherited property names", () => {
    expect(explainAnomaly("clock_skew")).toBe("unrecognized anomaly: clock_skew");
    expect(explainAnomaly("toString")).toBe("unrecognized anomaly: toString");
  });
});
