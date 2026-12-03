import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { CARD } from "@/components/ui";
const TONE = {
  brand: "bg-brand-tint text-brand",
  incident: "bg-incident-tint text-incident",
  info: "bg-info-tint text-info",
  warn: "bg-warn-tint text-warn",
  ok: "bg-ok-tint text-ok",
} as const;
type Tone = keyof typeof TONE;
function IconChip({ icon: Icon, tone }: { icon: LucideIcon; tone: Tone }) {
  return (
    <span aria-hidden="true" className={`grid size-7 shrink-0 place-items-center rounded-md ${TONE[tone]}`}>
      <Icon className="size-4" />
    </span>
  );
}
/** One overview metric: label, mono value and stored supporting values only (no trends). */
export function MetricTile({
  icon,
  tone = "brand",
  label,
  value,
  detail,
  className = "",
}: {
  icon: LucideIcon;
  tone?: Tone;
  label: string;
  value: string;
  detail?: ReactNode;
  className?: string;
}) {
  return (
    <dl className={`${CARD} flex min-w-0 flex-col gap-2 p-4 ${className}`}>
      <dt className="flex items-center justify-between gap-2 text-xs font-medium uppercase tracking-[0.12em] text-fg-muted">
        {label}
        <IconChip icon={icon} tone={tone} />
      </dt>
      <dd className="break-words font-mono text-2xl font-semibold tabular-nums text-fg md:text-3xl">{value}</dd>
      {detail ? <dd className="font-mono text-xs leading-relaxed text-fg-muted tabular-nums">{detail}</dd> : null}
    </dl>
  );
}
/** Bento tile: icon, `h2` title, one-line visible text summary, then the chart or content. */
export function ChartTile({
  icon,
  tone = "brand",
  title,
  summary,
  actions,
  className = "",
  children,
}: {
  icon: LucideIcon;
  tone?: Tone;
  title: string;
  summary?: ReactNode;
  actions?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className={`${CARD} flex min-w-0 flex-col gap-4 p-4 ${className}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 items-start gap-2.5">
          <IconChip icon={icon} tone={tone} />
          <div className="flex min-w-0 flex-col gap-0.5">
            <h2 className="text-sm font-semibold tracking-tight text-fg">{title}</h2>
            {summary ? <p className="font-mono text-xs text-fg-muted tabular-nums">{summary}</p> : null}
          </div>
        </div>
        {actions}
      </div>
      <div className="flex min-w-0 flex-1 flex-col">{children}</div>
    </section>
  );
}
