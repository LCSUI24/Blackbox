// Exact texts of Requirement 12.7.
export const ANOMALY_TEXT: Readonly<Record<string, string>> = {
  missing_start: "the request start event was not received",
  missing_end: "the request end event was not received",
  sequence_gap: "one or more events between the first and last are missing",
  duplicate_sequence: "two different events share a sequence number",
  missing_parent: "an event references a parent event that was not received",
};

export function explainAnomaly(anomaly: string): string {
  return Object.hasOwn(ANOMALY_TEXT, anomaly)
    ? ANOMALY_TEXT[anomaly]
    : `unrecognized anomaly: ${anomaly}`;
}
