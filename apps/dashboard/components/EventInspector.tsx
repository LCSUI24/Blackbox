import { formatUtc } from "@/lib/format";
import type { EventView } from "@/lib/types";

/** Every field of the selected Event; captured values are React text, payload in <pre> (Req 12.5, 21). */
export function EventInspector({ event }: { event: EventView | null }) {
  if (event === null) return <p className="text-fg-muted">No event selected.</p>;
  const rows: [string, string][] = [
    ["type", event.type],
    ["operation", event.operation],
    ["sequence", String(event.sequence)],
    ["event_id", event.event_id],
    ["parent_event_id", event.parent_event_id ?? "—"],
    ["recorded_at", formatUtc(event.recorded_at)],
    ["received_at", formatUtc(event.received_at)],
    ["missing_fields", event.missing_fields.length ? event.missing_fields.join(", ") : "none"],
  ];
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-fg-muted">{k}</dt>
            <dd className="break-all font-mono text-xs leading-5">{v}</dd>
          </div>
        ))}
      </dl>
      <div>
        <h3 className="mb-1 text-fg-muted">safe_payload</h3>
        <pre className="max-h-96 overflow-auto rounded-md border border-line bg-canvas p-3 font-mono text-xs">
          {JSON.stringify(event.safe_payload, null, 2)}
        </pre>
      </div>
    </div>
  );
}
