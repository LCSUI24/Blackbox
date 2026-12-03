import { CARD } from "@/components/ui";
const BLOCK = "skeleton rounded-md";
/** Chart tile placeholder: title bar plus a plot well; also the `next/dynamic` loading fallback. */
export function ChartSkeleton() {
  return (
    <div aria-hidden="true" className="flex h-full min-h-48 flex-col gap-3">
      <div className={`${BLOCK} h-3 w-28`} />
      <div className={`${BLOCK} min-h-36 flex-1 border border-line`} />
    </div>
  );
}
function CardSkeleton() {
  return (
    <div className={`${CARD} flex flex-col gap-3 p-4`}>
      <div className={`${BLOCK} h-3 w-20`} />
      <div className={`${BLOCK} h-7 w-24`} />
    </div>
  );
}
/**
 * Loading indicator with a text label (Req 14.1). `rows`: list rows; `cards`: a metric-tile row
 * over chart tiles. The shimmer is static under reduced motion.
 */
export function Skeleton({
  label = "Loading…",
  rows = 3,
  variant = "rows",
}: {
  label?: string;
  rows?: number;
  variant?: "rows" | "cards";
}) {
  return (
    <div role="status" aria-busy="true" className="flex flex-col gap-4">
      <p className="font-mono text-sm text-fg-muted">{label}</p>
      {variant === "cards" ? (
        <div aria-hidden="true" className="flex flex-col gap-4">
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            {Array.from({ length: 4 }, (_, i) => (
              <CardSkeleton key={i} />
            ))}
          </div>
          <div className="grid gap-4 md:grid-cols-6">
            {Array.from({ length: Math.max(1, rows) }, (_, i) => (
              <div key={i} className={`${CARD} p-4 ${i % 3 === 0 ? "md:col-span-4" : "md:col-span-2"}`}>
                <ChartSkeleton />
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div aria-hidden="true" className={`${CARD} flex flex-col divide-y divide-line overflow-hidden`}>
          {Array.from({ length: rows }, (_, i) => (
            <div key={i} className="flex items-center gap-3 px-4 py-3">
              <div className={`${BLOCK} h-5 w-20 shrink-0`} />
              <div className={`${BLOCK} h-3 min-w-0 flex-1`} />
              <div className={`${BLOCK} hidden h-3 w-24 shrink-0 md:block`} />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
