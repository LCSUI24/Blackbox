import type { ReactNode } from "react";
import { FOCUS } from "@/components/ui";
import { formatUtc } from "@/lib/format";
import { formatOffset } from "@/lib/rewind";
import type { EventView } from "@/lib/types";

function Group({ title, rows, children }: { title: string; rows: [string, string][]; children?: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5 border-t border-line pt-3">
      <h3 className="font-mono text-[11px] font-medium uppercase tracking-[0.12em] text-fg-subtle">{title}</h3>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="font-mono text-xs leading-5 text-fg-muted">{k}</dt>
            <dd className="break-all font-mono text-xs leading-5">{v}</dd>
          </div>
        ))}
      </dl>
      {children}
    </div>
  );
}

/**
 * Every field of the selected Event in Identity / Timing / Payload groups; captured values are
 * React text, payload in <pre> (Req 12.5, 21). The summary strip shows the 1-based step and the
 * offset from the first event's recorded_at (visual-redesign 5.1, 5.2); the operation appears once.
 */
export function EventInspector({
  event,
  step,
  offsetMs,
}: {
  event: EventView | null;
  step: number | null;
  offsetMs: number | null;
}) {
  if (event === null) return <p className="text-fg-muted">No event selected.</p>;
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-line bg-sunken px-3 py-2 font-mono tabular-nums">
        <span className="flex items-baseline gap-2 text-xs text-fg-muted">
          <span className="text-sm font-semibold text-brand">{step === null ? "—" : `#${step + 1}`}</span>
          {event.type}
        </span>
        <span className="text-sm font-semibold text-fg">{formatOffset(offsetMs)}</span>
      </div>
      <Group
        title="Identity"
        rows={[
          ["type", event.type],
          ["operation", event.operation],
          ["sequence", String(event.sequence)],
          ["event_id", event.event_id],
          ["parent_event_id", event.parent_event_id ?? "—"],
        ]}
      />
      <Group
        title="Timing"
        rows={[
          ["offset", formatOffset(offsetMs)],
          ["recorded_at", formatUtc(event.recorded_at)],
          ["received_at", formatUtc(event.received_at)],
        ]}
      />
      <Group
        title="Payload"
        rows={[["missing_fields", event.missing_fields.length ? event.missing_fields.join(", ") : "none"]]}
      >
        <p className="mt-1 font-mono text-xs text-fg-muted">safe_payload</p>
        <pre className={`max-h-96 overflow-auto rounded-md border border-line bg-sunken p-3 font-mono text-xs ${FOCUS}`}>
          {JSON.stringify(event.safe_payload, null, 2)}
        </pre>
      </Group>
    </div>
  );
}
