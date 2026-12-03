"use client";

import { useMemo, useState, type KeyboardEvent, type ReactNode } from "react";
import { EventInspector } from "@/components/EventInspector";
import { RewindControls } from "@/components/RewindControls";
import { StateDiff } from "@/components/StateDiff";
import { Timeline } from "@/components/Timeline";
import { clampStep, parseStep, snapshotsFromEvents, stateAtStep, stepForKey } from "@/lib/rewind";
import type { EventView } from "@/lib/types";

function Pane({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-3 rounded-md border border-line bg-surface p-4">
      <h2 className="font-mono text-sm font-semibold">{title}</h2>
      {children}
    </section>
  );
}

/**
 * Three-pane rewind view (Req 12.2–12.6, 12.10, 12.11, 12.13, 12.14). Snapshots come from the
 * same `events` that fill the timeline, so timeline and state cannot disagree.
 */
export function TraceExplorer({
  events,
  rawStep,
}: {
  events: EventView[];
  rawStep: string | string[] | undefined;
}) {
  const n = events.length;
  const snapshots = useMemo(() => snapshotsFromEvents(events), [events]);
  const [step, setStep] = useState<number | null>(() => parseStep(rawStep, n));

  const select = (next: number | null) => {
    const s = next === null ? null : clampStep(next, n);
    setStep(s);
    if (s === null) return;
    const url = new URL(window.location.href);
    url.searchParams.set("step", String(s));
    window.history.replaceState(null, "", url);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    // The range input already handles these keys natively.
    if (e.target instanceof HTMLInputElement && e.target.type === "range") return;
    const next = stepForKey(step, n, e.key);
    if (next === undefined) return;
    e.preventDefault();
    select(next);
  };

  const event = step === null ? null : events[step];
  const valueText = event ? `Step ${step} of ${n - 1}, ${event.type} ${event.operation}` : "No steps";

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      <section
        aria-label="Timeline"
        role="group"
        onKeyDown={onKeyDown}
        className="flex min-w-0 flex-col gap-3 rounded-md border border-line bg-surface p-4"
      >
        <h2 className="font-mono text-sm font-semibold">Timeline</h2>
        <RewindControls step={step} n={n} valueText={valueText} onSelect={select} />
        {n === 0 ? (
          <p className="text-fg-muted">No events recorded for this trace</p>
        ) : (
          <Timeline events={events} step={step} onSelect={select} />
        )}
      </section>
      <Pane title="Event">
        <EventInspector event={event} />
      </Pane>
      <Pane title={step === null ? "State" : `State at step ${step}`}>
        <StateDiff snapshot={stateAtStep(snapshots, step)} />
      </Pane>
    </div>
  );
}
