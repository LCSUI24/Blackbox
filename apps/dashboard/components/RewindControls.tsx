import { ChevronFirst, ChevronLast, ChevronLeft, ChevronRight } from "lucide-react";
import { FOCUS } from "@/components/ui";

// Joined transport buttons: 44 px touch targets on mobile, 32 px from md (design.md, Touch).
const BUTTON = `relative inline-flex size-11 items-center justify-center bg-raised text-fg-muted transition-colors duration-150 hover:bg-overlay hover:text-fg disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-raised first:rounded-l-[5px] last:rounded-r-[5px] md:size-8 ${FOCUS} focus-visible:z-10`;

// Scrubber marker per event type; decorative, so color is not the only carrier (the timeline has text).
const MARK: Record<string, string> = {
  request_start: "h-2.5 w-0.5 bg-fg-subtle",
  request_end: "h-2.5 w-0.5 bg-fg-subtle",
  domain_event: "h-1.5 w-0.5 bg-fg-subtle",
  state_snapshot: "h-3 w-1 rounded-sm bg-fg-muted",
  exception: "h-3 w-1 rounded-sm bg-incident",
};

/**
 * Transport controls (first/previous/next/last), a "Step N of M" readout with the recorded offset,
 * and a scrubber with one marker per event (Req 12.3, 12.13, 15.4; visual-redesign 5.2).
 * `step` is null when n = 0.
 */
export function RewindControls({
  step,
  types,
  offset,
  valueText,
  onSelect,
}: {
  step: number | null;
  types: readonly string[];
  offset: string;
  valueText: string;
  onSelect: (step: number) => void;
}) {
  const n = types.length;
  const none = step === null;
  const buttons = [
    { label: "First step", Icon: ChevronFirst, to: 0, off: none || step === 0 },
    { label: "Previous step", Icon: ChevronLeft, to: (step ?? 0) - 1, off: none || step === 0 },
    { label: "Next step", Icon: ChevronRight, to: (step ?? 0) + 1, off: none || step === n - 1 },
    { label: "Last step", Icon: ChevronLast, to: n - 1, off: none || step === n - 1 },
  ];
  return (
    <div className="flex flex-col gap-3 rounded-md border border-line bg-sunken p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex divide-x divide-line-strong rounded-md border border-control">
          {buttons.map(({ label, Icon, to, off }) => (
            <button key={label} type="button" aria-label={label} disabled={off} onClick={() => onSelect(to)} className={BUTTON}>
              <Icon aria-hidden="true" className="size-4" />
            </button>
          ))}
        </div>
        <div className="flex items-baseline gap-2 font-mono tabular-nums">
          <span className="text-xs text-fg">{none ? "No steps" : `Step ${step + 1} of ${n}`}</span>
          {none ? null : <span className="text-xs text-brand">{offset}</span>}
        </div>
      </div>
      <div className="flex flex-col gap-1">
        {/* Markers and thumb are both 16 px wide and spread edge to edge, so marker i sits under step i. */}
        <div aria-hidden="true" className="flex h-3 items-end justify-between overflow-hidden">
          {types.map((t, i) => (
            <span key={i} className="flex w-4 min-w-0 justify-center">
              <span className={`${i === step ? "h-3 w-1 rounded-sm bg-brand" : (MARK[t] ?? "h-1.5 w-0.5 bg-fg-subtle")}`} />
            </span>
          ))}
        </div>
        <input
          type="range"
          aria-label="Step"
          aria-valuetext={valueText}
          min={0}
          max={Math.max(0, n - 1)}
          value={step ?? 0}
          disabled={none}
          onChange={(e) => onSelect(Number(e.target.value))}
          className={`m-0 w-full accent-brand disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`}
        />
      </div>
    </div>
  );
}
