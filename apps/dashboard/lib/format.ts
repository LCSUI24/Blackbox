import type { IncidentCounts, Trigger } from "@/lib/types";

export type StatusClass = "2xx" | "3xx" | "4xx" | "5xx" | "none";

/** 500000 → "Rp 500,000". */
export function formatRupiah(amount: number): string {
  return `Rp ${amount.toLocaleString("en-US")}`;
}

/** ISO timestamp → "2026-12-02 10:15:03 UTC"; null or unparsable → "—". */
export function formatUtc(iso: string | null): string {
  if (iso === null) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return `${d.toISOString().slice(0, 19).replace("T", " ")} UTC`;
}

/** First 8 characters of an id followed by an ellipsis. */
export function shortId(id: string): string {
  return id.length <= 8 ? id : `${id.slice(0, 8)}…`;
}

/** HTTP status → Status_Class; null or outside 200–599 → "none". */
export function statusClass(status: number | null): StatusClass {
  if (status === null || status < 200 || status > 599) return "none";
  return `${Math.floor(status / 100)}xx` as StatusClass;
}

/** Incidents per trace in percent with one decimal; "—" when there are no traces. */
export function incidentRate(incidents: number, traces: number): string {
  return traces === 0 ? "—" : `${((incidents / traces) * 100).toFixed(1)}%`;
}

const TRIGGER_LABEL: Record<Trigger, string> = {
  http_5xx: "HTTP 5xx",
  exception: "Exception",
  invariant_violation: "Invariant violation",
};

/** Bars sorted by count desc (stable, so ties keep http_5xx, exception, invariant_violation). */
export function triggerBars(c: IncidentCounts): {
  max: number;
  bars: { key: Trigger; label: string; count: number }[];
} {
  const bars = (Object.keys(TRIGGER_LABEL) as Trigger[])
    .map((key) => ({ key, label: TRIGGER_LABEL[key], count: c[key] }))
    .sort((a, b) => b.count - a.count);
  return { max: Math.max(1, ...bars.map((b) => b.count)), bars };
}

/** Elapsed time from `iso` to `now`: "just now", "42s ago", "3m ago", "5h ago", "2d ago"; unparsable → "—". */
export function relativeTime(iso: string, now: Date): string {
  const ms = now.getTime() - new Date(iso).getTime();
  if (Number.isNaN(ms)) return "—";
  const s = Math.floor(ms / 1000);
  if (s < 5) return "just now"; // also absorbs small clock skew (future timestamps)
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86_400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86_400)}d ago`;
}