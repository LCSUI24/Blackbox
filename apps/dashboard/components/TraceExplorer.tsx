"use client";

import { useMemo, useState, type KeyboardEvent } from "react";
import { EventInspector } from "@/components/EventInspector";
import { RewindControls } from "@/components/RewindControls";
import { StateCorruption } from "@/components/StateCorruption";
import { StateDiff } from "@/components/StateDiff";
import { InvariantEvidence } from "@/components/InvariantEvidence";
import { Timeline } from "@/components/Timeline";
import { Panel } from "@/components/ui";
import { failedCheckoutEvidence } from "@/lib/diff";
import { invariantResults, resultsAtStep } from "@/lib/invariants";
import {
  clampStep,
  formatOffset,
  offsetsMs,
  parseStep,
  snapshotsFromEvents,
  stateAtStep,
  stepForKey,
} from "@/lib/rewind";
import type { Completeness, EventView } from "@/lib/types";

/**
 * Three-pane rewind view (Req 12.2–12.6, 12.10, 12.11, 12.13, 12.14). Snapshots come from the
 * same `events` that fill the timeline, so timeline and state cannot disagree.
 */
export function TraceExplorer({
  events,
  completeness,
  rawStep,
}: {
  events: EventView[];
  completeness: Completeness;
  rawStep: string | string[] | undefined;
}) {
  const n = events.length;
  const snapshots = useMemo(() => snapshotsFromEvents(events), [events]);
  const results = useMemo(() => invariantResults(events), [events]);
  const offsets = useMemo(() => offsetsMs(events), [events]);
  const types = useMemo(() => events.map((e) => e.type), [events]);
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
  const offset = step === null ? null : (offsets[step] ?? null);
  const snapshot = stateAtStep(snapshots, step);
  // Rewind shows only what was recorded at or before the selected step: later invariant
  // results and the later request_end that confirms a failed checkout stay hidden.
  const shownResults = resultsAtStep(results, step);
  const supported = step !== null && failedCheckoutEvidence(events.slice(0, step + 1), completeness);
  // Display_Step is 1-based everywhere it is shown; `step`, `?step=` and onSelect stay 0-based.
  const shown = step === null ? null : step + 1;
  const valueText =
    event && shown !== null ? `Step ${shown} of ${n}, ${event.type} ${event.operation}` : "No steps";

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      <Panel
        title="Timeline"
        role="group"
        onKeyDown={onKeyDown}
        actions={<span className="font-mono text-xs tabular-nums text-fg-subtle">{n} events</span>}
      >
        <RewindControls
          step={step}
          types={types}
          offset={formatOffset(offset)}
          valueText={valueText}
          onSelect={select}
        />
        {n === 0 ? (
          <p className="text-fg-muted">No events recorded for this trace</p>
        ) : (
          <Timeline events={events} offsets={offsets} step={step} onSelect={select} />
        )}
      </Panel>
      <Panel title="Event">
        <EventInspector event={event} step={step} offsetMs={offset} />
      </Panel>
      {/* The region name keeps the "State" prefix the e2e specs and screen readers rely on. */}
      <Panel
        title={shown === null ? "State" : `Recorded state at step ${shown}`}
        label={shown === null ? "State" : `State: recorded at step ${shown}`}
      >
        {results.length > 0 ? (
          <InvariantEvidence results={shownResults} onSelect={select} />
        ) : (
          <StateCorruption snapshot={snapshot} supported={supported} />
        )}
        <StateDiff snapshot={snapshot} />
      </Panel>
    </div>
  );
}
