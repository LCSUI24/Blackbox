import type { EventView } from "@/lib/types";

/** Events in Timeline_Order as step buttons; the selected one has aria-current="step" (Req 12.2). */
export function Timeline({
  events,
  step,
  onSelect,
}: {
  events: readonly EventView[];
  step: number | null;
  onSelect: (step: number) => void;
}) {
  return (
    <ol className="flex flex-col gap-0.5">
      {events.map((e, i) => {
        const selected = i === step;
        return (
          <li key={e.event_id}>
            <button
              type="button"
              aria-current={selected ? "step" : undefined}
              onClick={() => onSelect(i)}
              className={`flex w-full min-w-0 items-baseline gap-2 rounded-md border-l-2 px-2 py-1 text-left font-mono text-xs transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand ${
                selected ? "border-brand bg-brand-tint text-fg" : "border-transparent text-fg-muted hover:bg-raised"
              }`}
            >
              <span className="w-6 shrink-0 tabular-nums">{i}</span>
              <span className="shrink-0 tabular-nums">#{e.sequence}</span>
              <span className="shrink-0">{e.type}</span>
              <span className="min-w-0 truncate">{e.operation}</span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}
