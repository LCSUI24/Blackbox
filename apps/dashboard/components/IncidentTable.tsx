import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { StatusBadge } from "@/components/StatusBadge";
import { CARD } from "@/components/ui";
import { formatUtc, relativeTime, shortId } from "@/lib/format";
import type { IncidentItem } from "@/lib/types";

const TH = "px-3 py-2.5 text-left font-mono text-[11px] font-medium uppercase tracking-[0.08em] text-fg-subtle";
const TD = "px-3 py-3 align-middle";
// The link's ::after covers its `relative` row or card, so the whole item is one click target.
// Focus is drawn on that ::after (outline on <tr> is unreliable across browsers).
const STRETCH =
  "inline-flex after:absolute after:inset-0 after:rounded-md focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-brand";
const ITEM =
  "group relative transition-colors duration-150 hover:bg-raised focus-within:bg-raised active:bg-overlay";

function IncidentLink({ incident }: { incident: IncidentItem }) {
  return (
    <Link href={`/incidents/${incident.id}`} className={STRETCH}>
      <StatusBadge kind="trigger" value={incident.trigger} />
      <span className="sr-only">, opened {formatUtc(incident.opened_at)}</span>
    </Link>
  );
}

function OpenChip() {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-md border border-line-strong px-1.5 py-0.5 font-mono text-[11px] text-fg-muted">
      <span aria-hidden="true" className="size-1.5 rounded-full bg-incident" />
      Open
    </span>
  );
}

function Request({ incident }: { incident: IncidentItem }) {
  return (
    <span className="flex min-w-0 items-center gap-2">
      <span className="shrink-0 rounded border border-line-strong bg-raised px-1.5 py-0.5 font-mono text-[11px] font-semibold tracking-wide text-fg-muted">
        {incident.method ?? "—"}
      </span>
      <span className="break-all font-mono text-[13px] text-fg">{incident.route ?? "—"}</span>
    </span>
  );
}

function Opened({ iso, now }: { iso: string; now: Date }) {
  return (
    <span className="flex flex-col font-mono tabular-nums">
      <time dateTime={iso} className="text-[13px] text-fg">
        {relativeTime(iso, now)}
      </time>
      <span className="whitespace-nowrap text-[11px] text-fg-subtle">{formatUtc(iso)}</span>
    </span>
  );
}

const CHEVRON =
  "size-4 shrink-0 text-fg-subtle transition-[color,transform] duration-150 group-hover:translate-x-0.5 group-hover:text-fg";

/**
 * Incident list (Req 4.1, 4.2): table from `md`, card list below; each row or card is one link.
 * `compact` (overview) drops the completeness and trace id columns. `now` anchors relative times
 * (computed once per render when omitted).
 */
export function IncidentTable({
  items,
  compact = false,
  now = new Date(),
}: {
  items: IncidentItem[];
  compact?: boolean;
  now?: Date;
}) {
  return (
    <>
      <div className={`hidden overflow-x-auto md:block ${CARD}`}>
        <table className="w-full border-collapse">
          <thead className="border-b border-line">
            <tr>
              <th scope="col" className={TH}>Trigger</th>
              <th scope="col" className={TH}>Request</th>
              <th scope="col" className={TH}>HTTP</th>
              {compact ? null : <th scope="col" className={TH}>Trace</th>}
              <th scope="col" className={TH}>Opened</th>
              {compact ? null : <th scope="col" className={TH}>Trace id</th>}
              <th scope="col" className="w-8"><span className="sr-only">Details</span></th>
            </tr>
          </thead>
          <tbody>
            {items.map((i) => (
              <tr key={i.id} className={`${ITEM} border-t border-line first:border-t-0`}>
                <td className={TD}>
                  <span className="flex flex-wrap items-center gap-2">
                    <IncidentLink incident={i} />
                    <OpenChip />
                  </span>
                </td>
                <td className={TD}>
                  <Request incident={i} />
                </td>
                <td className={TD}>
                  <StatusBadge kind="status" value={i.status_code} />
                </td>
                {compact ? null : (
                  <td className={TD}>
                    <StatusBadge kind="completeness" value={i.completeness} />
                  </td>
                )}
                <td className={TD}>
                  <Opened iso={i.opened_at} now={now} />
                </td>
                {compact ? null : (
                  <td className={`${TD} font-mono text-[13px] text-fg-muted`} title={i.trace_id}>
                    {shortId(i.trace_id)}
                  </td>
                )}
                <td className={`${TD} pr-4`}>
                  <ChevronRight aria-hidden="true" className={CHEVRON} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <ul className="flex flex-col gap-2 md:hidden">
        {items.map((i) => (
          <li key={i.id} className={`${CARD} ${ITEM} flex flex-col gap-2.5 p-4`}>
            <div className="flex items-start justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <IncidentLink incident={i} />
                <OpenChip />
              </div>
              <ChevronRight aria-hidden="true" className={CHEVRON} />
            </div>
            <Request incident={i} />
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge kind="status" value={i.status_code} />
              {compact ? null : <StatusBadge kind="completeness" value={i.completeness} />}
            </div>
            <div className="flex flex-wrap items-end justify-between gap-2 border-t border-line pt-2.5">
              <Opened iso={i.opened_at} now={now} />
              {compact ? null : (
                <span className="font-mono text-[11px] text-fg-subtle" title={i.trace_id}>
                  {shortId(i.trace_id)}
                </span>
              )}
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
