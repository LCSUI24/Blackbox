import { Info, TriangleAlert } from "lucide-react";
import { explainAnomaly } from "@/lib/anomalies";
import type { TraceSummary } from "@/lib/types";

/** Incomplete-trace warning, out-of-order note and truncation note (Req 12.7–12.9). */
export function CompletenessBanner({
  trace,
  truncated,
}: {
  trace: Pick<TraceSummary, "completeness" | "anomalies" | "out_of_order_count">;
  truncated: boolean;
}) {
  const incomplete = trace.completeness === "incomplete";
  const outOfOrder = trace.out_of_order_count > 0;
  if (!incomplete && !outOfOrder && !truncated) return null;
  return (
    <div className="flex flex-col gap-2">
      {incomplete ? (
        <section role="alert" className="rounded-md border border-warn bg-warn-tint p-3 text-fg">
          <h2 className="flex items-center gap-2 font-mono text-sm font-semibold text-warn">
            <TriangleAlert aria-hidden="true" className="size-4" />
            Incomplete trace
          </h2>
          <p className="mt-1">Evidence may be missing: analysis and generated tests can lack context.</p>
          <ul className="mt-1 list-disc pl-6">
            {trace.anomalies.length === 0 ? <li>no anomaly details were stored</li> : null}
            {trace.anomalies.map((a) => (
              <li key={a}>
                <span className="font-mono text-warn">{a}</span>: {explainAnomaly(a)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {outOfOrder ? (
        <p className="flex items-center gap-2 rounded-md border border-info bg-info-tint p-3 text-info">
          <Info aria-hidden="true" className="size-4 shrink-0" />
          {trace.out_of_order_count === 1
            ? "1 event arrived out of order; the timeline is sorted by sequence."
            : `${trace.out_of_order_count} events arrived out of order; the timeline is sorted by sequence.`}
        </p>
      ) : null}
      {truncated ? (
        <p className="flex items-center gap-2 rounded-md border border-info bg-info-tint p-3 text-info">
          <Info aria-hidden="true" className="size-4 shrink-0" />
          Only the first 1,000 events are shown.
        </p>
      ) : null}
    </div>
  );
}
