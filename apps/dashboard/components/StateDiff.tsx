import { fieldDiff, type FieldChange } from "@/lib/diff";
import type { Snapshot } from "@/lib/rewind";
import type { EventView } from "@/lib/types";

const CHANGE_CLASS: Record<FieldChange, string> = {
  changed: "text-warn",
  added: "text-ok",
  removed: "text-incident",
  unchanged: "text-fg-subtle",
};

// Values are shown as JSON text so 0, "", null and nested data stay distinguishable.
const show = (v: unknown): string => (v === undefined ? "—" : JSON.stringify(v));

/** Field_Diffs of State_At_Step with missing_fields (Req 12.6). */
export function StateDiff({ snapshot }: { snapshot: Snapshot<EventView> | null }) {
  if (snapshot === null) return <p className="text-fg-muted">No state captured yet at this step</p>;
  const diffs = fieldDiff(snapshot.pre, snapshot.post);
  const missing = snapshot.event.missing_fields;
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <p className="font-mono text-xs text-fg-muted">
        <span className="break-all">{snapshot.event.operation}</span> · step {snapshot.step} · seq{" "}
        {snapshot.event.sequence}
      </p>
      {diffs.length === 0 ? (
        <p className="text-fg-muted">The snapshot has no fields.</p>
      ) : (
        <table className="w-full table-fixed text-left">
          <thead className="text-fg-muted">
            <tr>
              <th scope="col" className="pb-1 font-normal">Field</th>
              <th scope="col" className="pb-1 font-normal">Pre → post</th>
            </tr>
          </thead>
          <tbody>
            {diffs.map((d) => (
              <tr key={d.field} className="border-t border-line align-top">
                <th scope="row" className="break-all py-1.5 pr-2 font-mono text-xs font-normal">
                  {d.field}
                </th>
                <td className="py-1.5 font-mono text-xs">
                  <span className="break-all tabular-nums">
                    {show(d.pre)} → {show(d.post)}
                  </span>{" "}
                  <span className={CHANGE_CLASS[d.change]}>{d.change}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="text-fg-muted">
        Missing fields:{" "}
        <span className="break-all font-mono text-xs text-fg">
          {missing.length ? missing.join(", ") : "none"}
        </span>
      </p>
    </div>
  );
}
