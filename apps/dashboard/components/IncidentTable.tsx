import Link from "next/link";
import { StatusBadge } from "@/components/StatusBadge";
import { formatUtc, shortId } from "@/lib/format";
import type { IncidentItem } from "@/lib/types";

const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand";
const TH = "px-3 py-2 text-left text-xs font-medium text-fg-muted";
const TD = "px-3 py-2 align-middle";

function IncidentLink({ incident }: { incident: IncidentItem }) {
  return (
    <Link href={`/incidents/${incident.id}`} className={`inline-flex rounded-md ${FOCUS}`}>
      <StatusBadge kind="trigger" value={incident.trigger} />
      <span className="sr-only">, opened {formatUtc(incident.opened_at)}</span>
    </Link>
  );
}

/**
 * Incident list (Req 11.1): table from `md`, card list below (Req 15.6).
 * `compact` (overview) drops the completeness and trace id columns.
 */
export function IncidentTable({
  items,
  compact = false,
}: {
  items: IncidentItem[];
  compact?: boolean;
}) {
  return (
    <>
      <div className="hidden overflow-x-auto rounded-md border border-line md:block">
        <table className="w-full border-collapse bg-surface">
          <thead className="bg-raised">
            <tr>
              <th scope="col" className={TH}>Trigger</th>
              <th scope="col" className={TH}>Method</th>
              <th scope="col" className={TH}>Route</th>
              <th scope="col" className={TH}>HTTP</th>
              {compact ? null : <th scope="col" className={TH}>Trace</th>}
              <th scope="col" className={TH}>Opened (UTC)</th>
              {compact ? null : <th scope="col" className={TH}>Trace id</th>}
            </tr>
          </thead>
          <tbody>
            {items.map((i) => (
              <tr key={i.id} className="border-t border-line hover:bg-raised">
                <td className={TD}>
                  <IncidentLink incident={i} />
                </td>
                <td className={`${TD} font-mono text-[13px]`}>{i.method ?? "—"}</td>
                <td className={`${TD} break-all font-mono text-[13px]`}>{i.route ?? "—"}</td>
                <td className={TD}>
                  <StatusBadge kind="status" value={i.status_code} />
                </td>
                {compact ? null : (
                  <td className={TD}>
                    <StatusBadge kind="completeness" value={i.completeness} />
                  </td>
                )}
                <td className={`${TD} whitespace-nowrap font-mono text-[13px] tabular-nums`}>
                  {formatUtc(i.opened_at)}
                </td>
                {compact ? null : (
                  <td className={`${TD} font-mono text-[13px]`} title={i.trace_id}>
                    {shortId(i.trace_id)}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <ul className="flex flex-col gap-2 md:hidden">
        {items.map((i) => (
          <li key={i.id} className="flex flex-col gap-1.5 rounded-md border border-line bg-surface p-3">
            <div className="flex flex-wrap items-center gap-2">
              <IncidentLink incident={i} />
              {compact ? null : <StatusBadge kind="completeness" value={i.completeness} />}
            </div>
            <div className="flex flex-wrap items-center gap-2 font-mono text-[13px]">
              <span className="break-all">
                {i.method ?? "—"} {i.route ?? "—"}
              </span>
              <StatusBadge kind="status" value={i.status_code} />
            </div>
            <p className="font-mono text-[13px] text-fg-muted tabular-nums">
              Opened {formatUtc(i.opened_at)}
              {compact ? null : <> · {shortId(i.trace_id)}</>}
            </p>
          </li>
        ))}
      </ul>
    </>
  );
}
