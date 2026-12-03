import {
  Bug,
  Circle,
  CircleCheck,
  CircleDashed,
  CircleHelp,
  CircleX,
  ServerCrash,
  ShieldAlert,
  ShieldCheck,
  ShieldX,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import { explainAnomaly } from "@/lib/anomalies";
import { statusClass } from "@/lib/format";
import type { Outcome, Verdict } from "@/lib/types";

type Tone = "ok" | "warn" | "incident" | "info" | "none";

// Static class strings so Tailwind can see them.
const TONE_CLASS: Record<Tone, string> = {
  ok: "bg-ok-tint text-ok",
  warn: "bg-warn-tint text-warn",
  incident: "bg-incident-tint text-incident",
  info: "bg-info-tint text-info",
  none: "bg-raised text-fg-subtle",
};

const STATUS_TONE = { "2xx": "ok", "3xx": "info", "4xx": "warn", "5xx": "incident" } as const;

export type StatusBadgeProps =
  | { kind: "trigger"; value: "exception" | "http_5xx" | "invariant_violation" }
  | { kind: "completeness"; value: "complete" | "incomplete" }
  | { kind: "status"; value: number | null }
  | { kind: "anomaly"; value: string }
  | { kind: "verdict"; value: Verdict }
  | { kind: "outcome"; value: Outcome };

export const VERDICT: Record<Verdict, { tone: Tone; Icon: LucideIcon; label: string }> = {
  VERIFIED: { tone: "ok", Icon: ShieldCheck, label: "Verified" },
  NOT_VERIFIED: { tone: "incident", Icon: ShieldX, label: "Not verified" },
  INCONCLUSIVE: { tone: "warn", Icon: CircleHelp, label: "Inconclusive" },
};

const OUTCOME: Record<Outcome, { tone: Tone; Icon: LucideIcon; label: string }> = {
  FAIL_EXPECTED: { tone: "info", Icon: CircleX, label: "Failed as expected" },
  PASS: { tone: "ok", Icon: CircleCheck, label: "Passed" },
  INCONCLUSIVE: { tone: "warn", Icon: CircleHelp, label: "Inconclusive" },
};

function resolve(p: StatusBadgeProps): { tone: Tone; Icon: LucideIcon; label: string } {
  switch (p.kind) {
    case "trigger":
      if (p.value === "http_5xx") return { tone: "incident", Icon: ServerCrash, label: "HTTP 5xx" };
      if (p.value === "exception") return { tone: "incident", Icon: Bug, label: "Exception" };
      return { tone: "incident", Icon: ShieldAlert, label: "Invariant violation" };
    case "completeness":
      return p.value === "complete"
        ? { tone: "ok", Icon: CircleCheck, label: "Complete" }
        : { tone: "warn", Icon: TriangleAlert, label: "Incomplete" };
    case "status": {
      const cls = statusClass(p.value);
      if (cls === "none") return { tone: "none", Icon: CircleDashed, label: "No status" };
      return { tone: STATUS_TONE[cls], Icon: Circle, label: String(p.value) };
    }
    case "anomaly":
      return { tone: "warn", Icon: TriangleAlert, label: explainAnomaly(p.value) };
    case "verdict":
      return VERDICT[p.value];
    case "outcome":
      return OUTCOME[p.value];
  }
}

/** Status color always paired with an icon and a visible text label (Req 15.2). */
export function StatusBadge(props: StatusBadgeProps) {
  const { tone, Icon, label } = resolve(props);
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-xs font-medium ${TONE_CLASS[tone]}`}
    >
      <Icon aria-hidden="true" className="size-3.5 shrink-0" />
      <span>{label}</span>
    </span>
  );
}
