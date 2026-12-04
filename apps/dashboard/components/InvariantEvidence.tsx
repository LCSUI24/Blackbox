import { CircleCheck, CircleHelp, ShieldAlert, type LucideIcon } from "lucide-react";
import { BUTTON } from "@/components/ui";
import type { InvariantOutcome, InvariantResult } from "@/lib/invariants";

const num = (v: number | null) => (v === null ? "—" : v.toLocaleString("en-US"));
const signed = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toLocaleString("en-US")}`;

// Insufficient evidence keeps the neutral tone: it is not a violation (Req 7.4).
const TONE: Record<InvariantOutcome, { label: string; Icon: LucideIcon; box: string; text: string }> = {
  VIOLATED: {
    label: "Violated",
    Icon: ShieldAlert,
    box: "border-incident/60 border-l-4 border-l-incident bg-incident-tint",
    text: "text-incident",
  },
  PASS: { label: "Passed", Icon: CircleCheck, box: "border-line border-l-4 border-l-ok bg-sunken", text: "text-ok" },
  INSUFFICIENT_EVIDENCE: {
    label: "Insufficient evidence",
    Icon: CircleHelp,
    box: "border-line border-l-4 border-l-line-strong bg-sunken",
    text: "text-fg-muted",
  },
};

function Figure({ label, value, tone = "text-fg" }: { label: string; value: string; tone?: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5 rounded-md border border-line bg-sunken px-3 py-2">
      <dt className="font-mono text-[11px] uppercase tracking-[0.12em] text-fg-subtle">{label}</dt>
      <dd className={`break-all font-mono text-base font-semibold tabular-nums ${tone}`}>{value}</dd>
    </div>
  );
}

/**
 * Invariant evidence (Req 7.2, 7.4): one card per recorded Result_Event, in place of the
 * failed-checkout corruption callout. Captured strings render as text only.
 */
export function InvariantEvidence({
  results,
  onSelect,
}: {
  results: InvariantResult[];
  onSelect: (step: number) => void;
}) {
  return (
    <div className="flex flex-col gap-3">
      {results.map((r) => {
        const t = TONE[r.result];
        const showDiff = r.result !== "INSUFFICIENT_EVIDENCE" && r.difference !== null;
        return (
          <div key={r.eventId} className={`flex flex-col gap-3 rounded-md border p-3 ${t.box}`}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <h3 className={`flex items-center gap-2 font-mono text-sm font-semibold ${t.text}`}>
                <t.Icon aria-hidden="true" className="size-4 shrink-0" />
                {t.label}
              </h3>
              <span className="break-all font-mono text-[11px] uppercase tracking-[0.12em] text-fg-muted">
                {r.invariantId}
              </span>
            </div>
            <dl className="grid grid-cols-2 gap-2">
              <Figure label="Expected" value={num(r.expected)} />
              <Figure label="Actual" value={num(r.actual)} />
              {showDiff ? (
                <div className="col-span-2">
                  <Figure
                    label="Difference"
                    value={signed(r.difference as number)}
                    tone={r.result === "VIOLATED" ? "text-incident" : "text-fg"}
                  />
                </div>
              ) : null}
            </dl>
            {r.snapshotStep !== null ? (
              <button type="button" onClick={() => onSelect(r.snapshotStep as number)} className={`self-start ${BUTTON}`}>
                Snapshot at step {r.snapshotStep + 1}
              </button>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
