import { Bug, ServerCrash, ShieldAlert, type LucideIcon } from "lucide-react";
import { triggerBars } from "@/lib/format";
import type { IncidentCounts, Trigger } from "@/lib/types";

const ICON: Record<Trigger, LucideIcon> = {
  http_5xx: ServerCrash,
  exception: Bug,
  invariant_violation: ShieldAlert,
};

// Native <meter> styled via pseudo-element variants, so no `style=` width (structure steering).
// bg-none drops the browser's default gradient image, which otherwise paints over the token colors.
const METER =
  "h-2 w-full appearance-none rounded-sm bg-raised [&::-moz-meter-bar]:rounded-sm [&::-moz-meter-bar]:bg-none [&::-moz-meter-bar]:bg-incident [&::-webkit-meter-bar]:rounded-sm [&::-webkit-meter-bar]:border-0 [&::-webkit-meter-bar]:bg-none [&::-webkit-meter-bar]:bg-raised [&::-webkit-meter-optimum-value]:rounded-sm [&::-webkit-meter-optimum-value]:bg-none [&::-webkit-meter-optimum-value]:bg-incident";

/** Incidents by trigger as horizontal bars, count desc; the count is always text (Req 2.2). */
export function TriggerBars({ counts }: { counts: IncidentCounts }) {
  const { max, bars } = triggerBars(counts);
  return (
    <dl className="flex flex-col gap-3">
      {bars.map(({ key, label, count }) => {
        const Icon = ICON[key];
        return (
          <div key={key} className="grid grid-cols-[10rem_1fr] items-center gap-3 max-sm:grid-cols-1 max-sm:gap-1">
            <dt className="flex items-center gap-2 text-sm text-fg-muted">
              <Icon aria-hidden="true" className="size-4 shrink-0 text-incident" />
              {label}
            </dt>
            <dd className="flex items-center gap-3">
              <meter aria-hidden="true" min={0} max={max} value={count} className={METER} />
              <span className="w-10 shrink-0 text-right font-mono text-[13px] tabular-nums">
                {count.toLocaleString("en-US")}
              </span>
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
