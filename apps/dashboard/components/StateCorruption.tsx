import { TriangleAlert } from "lucide-react";
import { detectCorruption } from "@/lib/diff";
import type { Snapshot } from "@/lib/rewind";
import type { EventView } from "@/lib/types";

const num = (v: number) => v.toLocaleString("en-US");

function Figure({ label, value, tone, wide }: { label: string; value: string; tone: string; wide?: boolean }) {
  return (
    <div className={`flex min-w-0 flex-col gap-0.5 rounded-md border border-line bg-sunken px-3 py-2 ${wide ? "col-span-2" : ""}`}>
      <dt className="font-mono text-[11px] uppercase tracking-[0.12em] text-fg-subtle">{label}</dt>
      <dd className={`break-all font-mono text-base font-semibold tabular-nums ${tone}`}>{value}</dd>
    </div>
  );
}

/**
 * "State corruption" callout (Req 5.3): balance fell while order_count did not change, with the
 * numbers taken from this one recorded snapshot. Not a region, so the State pane stays the only
 * region named "State…". Persistent, not a toast: it is the finding, not a notification.
 */
export function StateCorruption({
  snapshot,
  supported,
}: {
  snapshot: Snapshot<EventView> | null;
  /** `failedCheckoutEvidence` for the trace (7.8). */
  supported: boolean;
}) {
  if (!supported || snapshot?.event.operation !== "checkout") return null;
  const c = detectCorruption(snapshot.pre, snapshot.post);
  if (!c) return null;
  const hasCount = Object.hasOwn(snapshot.pre, "order_count");
  // Share of the pre balance still present after the step, for the bar (0–100).
  const kept = c.pre > 0 ? Math.max(0, Math.min(100, (c.post / c.pre) * 100)) : 0;
  return (
    <div className="flex flex-col gap-3 rounded-md border border-incident/60 border-l-4 border-l-incident bg-incident-tint p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="flex items-center gap-2 font-mono text-sm font-semibold text-incident">
          <TriangleAlert aria-hidden="true" className="size-4 shrink-0" />
          State corruption
        </h3>
        <span className="font-mono text-[11px] uppercase tracking-[0.12em] text-fg-muted">
          Snapshot at step {snapshot.step + 1}
        </span>
      </div>
      <p className="text-[13px] text-fg">
        <span className="font-mono">balance</span> went down
        {hasCount ? (
          <>
            {" "}while <span className="font-mono">order_count</span> stayed{" "}
            <span className="font-mono tabular-nums">{JSON.stringify(snapshot.post.order_count)}</span>
          </>
        ) : null}
        .
      </p>
      {/* Two columns, difference full width: three columns wrap the figures in the ~300 px pane. */}
      <dl className="grid grid-cols-2 gap-2">
        <Figure label="Before" value={num(c.pre)} tone="text-fg" />
        <Figure label="After" value={num(c.post)} tone="text-fg" />
        <Figure label="Difference" value={`−${num(c.difference)}`} tone="text-incident" wide />
      </dl>
      {/* Decorative: the numbers above carry the meaning. SVG widths avoid inline styles. */}
      <svg aria-hidden="true" viewBox="0 0 100 6" preserveAspectRatio="none" className="h-2 w-full overflow-hidden rounded-full">
        <rect width="100" height="6" className="fill-incident/40" />
        <rect width={kept} height="6" className="fill-fg-muted" />
      </svg>
    </div>
  );
}
