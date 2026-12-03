import { fieldDiff, type FieldChange } from "@/lib/diff";
import type { Snapshot } from "@/lib/rewind";
import type { EventView } from "@/lib/types";

// Static class strings so Tailwind can see them; the badge text carries the meaning, not color.
const CHANGE_CLASS: Record<FieldChange, string> = {
  changed: "bg-warn-tint text-warn",
  added: "bg-ok-tint text-ok",
  removed: "bg-incident-tint text-incident",
  unchanged: "bg-raised text-fg-subtle",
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
        Snapshot <span className="break-all text-fg">{snapshot.event.operation}</span> · step{" "}
        {snapshot.step + 1} · seq {snapshot.event.sequence}
      </p>
      {diffs.length === 0 ? (
        <p className="text-fg-muted">The snapshot has no fields.</p>
      ) : (
        <table className="w-full table-fixed overflow-hidden rounded-md border border-line bg-sunken text-left">
          <thead className="bg-raised text-[11px] uppercase tracking-[0.12em] text-fg-subtle">
            <tr>
              <th scope="col" className="w-2/5 py-1.5 pl-2.5 font-mono font-normal">Field</th>
              <th scope="col" className="py-1.5 font-mono font-normal">Pre → post</th>
            </tr>
          </thead>
          <tbody>
            {diffs.map((d) => (
              <tr
                key={d.field}
                className={`border-t border-l-2 border-t-line align-top ${
                  d.change === "changed" ? "border-l-warn bg-warn-tint/40" : "border-l-transparent"
                }`}
              >
                <th scope="row" className="break-all py-2 pr-2 pl-2 font-mono text-xs font-normal">
                  {d.field}
                </th>
                <td className="py-2 pr-2 font-mono text-xs">
                  <span className="break-all tabular-nums">
                    <span className="text-fg-muted">{show(d.pre)}</span> →{" "}
                    <span className={d.change === "changed" ? "font-semibold text-fg" : "text-fg"}>{show(d.post)}</span>
                  </span>{" "}
                  <span className={`inline-block rounded-md px-1.5 py-0.5 text-[11px] font-medium ${CHANGE_CLASS[d.change]}`}>
                    {d.change}
                  </span>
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
