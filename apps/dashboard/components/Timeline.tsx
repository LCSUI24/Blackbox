import { Activity, Bug, Circle, Database, LogIn, LogOut, type LucideIcon } from "lucide-react";
import { FOCUS } from "@/components/ui";
import { formatOffset } from "@/lib/rewind";
import type { EventView } from "@/lib/types";

const ICON: Record<string, LucideIcon> = {
  request_start: LogIn,
  request_end: LogOut,
  exception: Bug,
  state_snapshot: Database,
  domain_event: Activity,
};

/**
 * Events in Timeline_Order as step buttons on a vertical rail, one icon per event type; the
 * selected one has aria-current="step" (Req 12.2; ui-redesign 3.3). The visible index is the
 * 1-based Display_Step; `step` and `onSelect` stay 0-based (visual-redesign 5.1).
 */
export function Timeline({
  events,
  offsets,
  step,
  onSelect,
}: {
  events: readonly EventView[];
  offsets: readonly (number | null)[];
  step: number | null;
  onSelect: (step: number) => void;
}) {
  return (
    // Rail sits under the icon centers: 2 px border + 8 px padding + half of the 20 px icon.
    <ol className="relative flex flex-col gap-0.5 before:absolute before:inset-y-3 before:left-[19.5px] before:w-px before:bg-line-strong">
      {events.map((e, i) => {
        const selected = i === step;
        const past = step !== null && i < step;
        const Icon = ICON[e.type] ?? Circle;
        return (
          <li key={e.event_id} className="relative">
            <button
              type="button"
              aria-current={selected ? "step" : undefined}
              onClick={() => onSelect(i)}
              className={`group flex w-full min-w-0 items-start gap-2 rounded-md border-l-2 px-2 py-1.5 text-left font-mono text-xs transition-colors duration-150 ${FOCUS} ${
                selected ? "border-brand bg-brand-tint text-fg" : "border-transparent text-fg-muted hover:bg-raised"
              }`}
            >
              <span
                className={`relative grid size-5 shrink-0 place-items-center rounded-full border transition-colors duration-150 ${
                  selected
                    ? "border-brand bg-canvas text-brand"
                    : e.type === "exception"
                      ? "border-incident bg-incident-tint text-incident"
                      : past
                        ? "border-line-strong bg-raised text-fg-muted"
                        : "border-line-strong bg-surface text-fg-subtle group-hover:bg-raised"
                }`}
              >
                <Icon aria-hidden="true" className="size-3" />
              </span>
              <span className={`w-8 shrink-0 tabular-nums ${selected ? "text-brand" : "text-fg-subtle"}`}>{`#${i + 1}`}</span>
              <span className={`shrink-0 ${selected ? "text-fg" : ""}`}>{e.type}</span>
              <span title={e.operation} className="min-w-0 flex-1 break-all text-fg-subtle">{e.operation}</span>
              <span className="shrink-0 tabular-nums text-fg-subtle">{formatOffset(offsets[i] ?? null)}</span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}
