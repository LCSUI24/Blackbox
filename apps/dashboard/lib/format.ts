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
