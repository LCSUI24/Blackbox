import { ChevronFirst, ChevronLast, ChevronLeft, ChevronRight } from "lucide-react";

const BUTTON =
  "inline-flex size-8 items-center justify-center rounded-md border border-control bg-raised transition-colors duration-150 hover:bg-surface disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand";

/** First/previous/next/last buttons and a scrubber (Req 12.3, 12.13, 15.4). `step` is null when n = 0. */
export function RewindControls({
  step,
  n,
  valueText,
  onSelect,
}: {
  step: number | null;
  n: number;
  valueText: string;
  onSelect: (step: number) => void;
}) {
  const none = step === null;
  const buttons = [
    { label: "First step", Icon: ChevronFirst, to: 0, off: none || step === 0 },
    { label: "Previous step", Icon: ChevronLeft, to: (step ?? 0) - 1, off: none || step === 0 },
    { label: "Next step", Icon: ChevronRight, to: (step ?? 0) + 1, off: none || step === n - 1 },
    { label: "Last step", Icon: ChevronLast, to: n - 1, off: none || step === n - 1 },
  ];
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-1">
        {buttons.map(({ label, Icon, to, off }) => (
          <button
            key={label}
            type="button"
            aria-label={label}
            disabled={off}
            onClick={() => onSelect(to)}
            className={BUTTON}
          >
            <Icon aria-hidden="true" className="size-4" />
          </button>
        ))}
        <span className="ml-2 font-mono text-xs tabular-nums text-fg-muted">
          {none ? "–/–" : `${step}/${n - 1}`}
        </span>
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
        className="w-full accent-brand disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
      />
    </div>
  );
}
