/** Loading indicator with a text label (Req 14.1); pulse only when motion is allowed. */
export function Skeleton({ label = "Loading…", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div role="status" className="flex flex-col gap-3">
      <p className="text-fg-muted">{label}</p>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} aria-hidden="true" className="h-8 rounded-md bg-raised motion-safe:animate-pulse" />
      ))}
    </div>
  );
}
