# Design Document: ui-redesign

## Overview

A restyle of the existing dashboard pages. Data flow, BFF routes, `lib/api.ts`, `lib/bff.ts` and `lib/types.ts` are unchanged. Server Components stay the default; client code stays in the existing leaves (`TraceExplorer`, `InvestigationPanel`, `DemoPanel`, `ErrorState`) plus two new small leaves (`NavLinks`, `CodeBlock`). No new dependency: icons are `lucide-react`, bars are CSS, highlighting is an in-house tokenizer.

## Architecture

```
layout.tsx → AppShell (server: guard + api.overview for identity) → Logo, NavLinks (client)
  /             page.tsx → MetricTile ×4, TriggerBars, IncidentTable compact
  /incidents    page.tsx → IncidentTable, Pager
  /incidents/id page.tsx → IncidentHeader, CompletenessBanner, TraceExplorer (client),
                           InvestigationPanel (client) → stepper, CodeBlock (client), VerdictBanner, RunCard
  /demo         page.tsx → DemoPanel (client) → product card, Developer controls, ResultCard
```

All calls go through the existing `lib/api.ts` (server) and `lib/bff.ts` (browser → BFF).

## Data Models

No new API types. `lib/types.ts` is unchanged. New UI-only types: `Token` (`lib/highlight.ts`), `StepState = "done" | "current" | "pending"` (`InvestigationPanel.tsx`), and the `triggerBars` return shape below.

## Adopted design-system decisions

Source: `ui-ux-pro-max` (`--design-system`, `--domain chart|ux|typography`, `--stack nextjs|html-tailwind`), filtered through `ponytail.md` and the existing tests.

| Area | Adopted |
|---|---|
| Style | Dark mode, flat graphite surfaces, 1 px `line` borders, `rounded-md`. One accent (`brand`) for identity, selection, focus and the primary action. Status colors only for status, always with icon + text. |
| Tokens | Keep every token in `globals.css` and its contrast pair. Add one: `--color-brand-hover: #FF9142` (primary button hover; canvas on it 8.69:1, it on surface 8.10:1), added to `PAIRS` in `lib/contrast.test.ts`. Code colors reuse tokens: keyword `brand`, string `ok`, number `info`, comment `fg-subtle`. |
| Typography | JetBrains Mono for headings, ids, hashes, numbers and code; IBM Plex Sans for UI text (already self-hosted via fontsource). Scale: page title `text-xl`, section `text-base`, pane `text-sm`, data `text-[13px]`, all `tabular-nums` for figures. |
| Density | Dense dashboard (8/10): `gap-4` between panels, `p-4` inside, `gap-6` between page sections. |
| Motion | 150 ms color/border transitions only; the existing global `prefers-reduced-motion` rule stays. |
| Focus | Keep `focus-visible:outline-2 outline-offset-2 outline-brand`, exported once as `FOCUS` from `components/ui.tsx`. |
| Touch | Rewind and action buttons `size-11 md:size-8` / `min-h-11 md:min-h-8` (44 px targets on mobile). |
| Chart | Category comparison → horizontal bars, sorted descending, direct text label and value on every bar, never color alone; values also in a `<dl>`. |
| Progress | Multi-step flow shows "Step N of 4" plus an ordered step list. |
| Tables | Whole-row link: the single row link gets `after:absolute after:inset-0`, the `<tr>` is `relative`; hover `bg-raised`, `focus-within` outline. |
| Next.js | Server Components by default; client components as leaves only. |

Rejected (one line each): skill palette (slate + green CTA) → conflicts with the approved graphite/orange brand. Phosphor icons → new dependency; lucide is installed. `focus:ring` → the a11y e2e checks `outline`, and ring shows on click. Glow text-shadow, gradients, glass → approved direction forbids them. GSAP scroll reveal → new dependency, motion 3/10. Chart.js/Recharts → three bars do not need a library. Google Fonts import → fonts are self-hosted. "FAQ/Documentation landing" pattern → not a dashboard. Activity-over-time chart → `GET /overview` returns no time buckets. Persisted `MASTER.md` → not needed.

## Components and interfaces

**Primitives — `components/ui.tsx` (new, server-safe):** `FOCUS`, `BUTTON` (secondary), `BUTTON_PRIMARY` (`bg-brand text-canvas hover:bg-brand-hover`), `Panel({label?, title, actions?, children})` (a `<section aria-label>` card; `label` defaults to `title`), `SectionHeader({title, actions?})`. Existing files replace their local `FOCUS`/`BUTTON` constants with these imports. `EmptyState`, `ErrorState`, `Skeleton`, `Pager`, `MetricTile`, `StatusBadge` are reused and restyled in place; `StatusBadge` markup (`<span>{label}</span>`) is unchanged.

**Shell:** `components/Logo.tsx` (inline SVG, `aria-hidden`): a rounded recorder case outlined in `brand` with a trace waveform and a record dot; wordmark "BlackBox" in mono. `components/NavLinks.tsx` (client, `usePathname`): items Overview (`LayoutDashboard`), Incidents (`Siren`), Playground (`FlaskConical`) with `isActive(href, path)` (`/` exact, others prefix) → `aria-current="page"` + 2 px brand left bar. `AppShell` becomes an async Server Component: `guard()` then `api.overview()`; on success it shows the project name and, if `is_demo`, a warn-toned "Demo environment" badge; on any failure it shows nothing. Sidebar is a `<header>` at `md+` width `w-56`; below `md` a top bar with wrapping nav.

**Overview (`app/page.tsx`):** four `MetricTile`s (Traces, Incidents, Incident rate, Incomplete traces) with 24 h detail lines from the API; `MetricTile.value` widens to `number | string`. `lib/format.ts` adds:

```ts
export function incidentRate(incidents: number, traces: number): string {
  return traces === 0 ? "—" : `${((incidents / traces) * 100).toFixed(1)}%`;
}
export function triggerBars(c: IncidentCounts): {
  max: number; // Math.max(1, ...counts), so an all-zero chart draws empty bars
  bars: { key: Trigger; label: string; count: number }[]; // count desc; ties in order http_5xx, exception, invariant_violation
};
```

`components/TriggerBars.tsx` (server) renders a `<dl>`: per bar, `<dt>` icon + label, `<dd>` with the count as text and an `aria-hidden` native `<meter min={0} max={max} value={count}>` styled through Tailwind pseudo-element variants (`[&::-webkit-meter-bar]`, `[&::-webkit-meter-optimum-value]`, `[&::-moz-meter-bar]`) in the `incident` tone. `<meter>` avoids `style=` props, which the structure steering forbids. Events total moves into the header line. Recent incidents use `IncidentTable compact`.

**Incident Explorer:** `IncidentTable` gets the whole-row link and mobile whole-card link (one `<a>` per item, text unchanged). `IncidentHeader` keeps the `<header>` element and all its texts; layout: line 1 trigger badge + `METHOD route` in `text-lg` mono; line 2 status, completeness, duration badges; line 3 meta `<dl>`. `CompletenessBanner` adds the sentence "Evidence may be missing: analysis and generated tests can lack context." `Timeline` adds a lucide icon per `type` (`request_start` LogIn, `request_end` LogOut, `exception` Bug, `state_snapshot` Database, `domain_event` Activity, other Circle) and a vertical rail; button structure `ol > li > button[aria-current=step]` unchanged. `RewindControls` shows "Step N of M" (1-based, mono). `EventInspector` groups rows into Identity / Timing / Payload. `StateDiff` keeps `{pre} → {post}` as one text run, adds a change badge and a `warn` left border on changed rows.

**Investigation (`InvestigationPanel.tsx`):** above the three regions, `<ol aria-label="Investigation progress">` with steps Analyze, Approve, Generate, Verify and "Step N of 4"; `stepState(inv, approved)` returns `done|current|pending` per step (Analyze done iff `analysis`; Approve done iff `approved || test`; Generate done iff `test`; Verify done iff `verification`; current = first not done). Pending-step hints use no Verdict_Wording ("Runs the test on both code versions"). Source chip: AI → `info` tone with `Sparkles`; "Rule-based fallback" → neutral tone with `ListChecks`. Suggested fix sits in a dashed-border box titled "Suggested fix · Advisory, not applied". Evidence `<li>` markup and classes are unchanged (unit test pins them).

`lib/highlight.ts`: `tokenizePython(src): {kind: "kw"|"str"|"com"|"num"|"text"; text: string}[]`, a single left-to-right scan: `#` to end of line → com; `'''`/`"""`/`'`/`"` (optional `rbfu` prefix) to the matching close or end of input → str; `\b\d[\d_]*(\.\d+)?\b` → num; identifiers in a fixed keyword set (`def class return assert import from as with if elif else for in while try except finally raise pass None True False and or not is lambda yield async await`) → kw; anything else → text, merged with adjacent text. `components/CodeBlock.tsx` (client) renders one `<pre><code>` with `<span className=…>` per token, plus Copy (`navigator.clipboard.writeText`, `role="status"` "Copied") and Download (existing `download`). The Test region keeps exactly one `<pre>` and exactly two `<dd>` whose text is a 64-hex hash.

Verify region: `VerdictBanner` inside the region, tone by verdict — VERIFIED `ok` + `ShieldCheck` (size-6); NOT_VERIFIED `incident` + `ShieldX`; INCONCLUSIVE `warn` + `CircleHelp` — containing the `StatusBadge`, the scope text once, "Applies to artifact …" and the two hashes once each. Runs: `lg:grid-cols-2` with `RunCard` regions "Buggy run" / "Fixed run"; output in a terminal panel (`bg-canvas`, title bar "pytest · {variant}", exit code + duration on the right, `<pre>` with `FOCUS`).

**Playground (`DemoPanel.tsx`, `app/demo/page.tsx`):** h1 stays "Checkout demo" with eyebrow "Interactive playground". Layout `lg:grid-cols-[1fr_20rem]`: left a product card ("Synthetic demo item", `Package` icon, price, starting balance, both tagged "Scenario", primary "Run checkout"); right a "Developer controls" `Panel` with the existing Scenario and Variant radio groups (labels unchanged). `SCENARIO = { balance: 500_000, price: 150_000 }` with a comment naming `db.py` and `demo.py`. `ResultCard` shows only `TriggerResult` fields; `consequence(result)` returns `{charged}` iff `http_status >= 500 && balance_after < balance_before && order_count === 0`, rendered as an incident-toned callout "Charged Rp X, no order created, HTTP {http_status}" with X = `balance_before - balance_after`.

## Error handling

Unchanged: every page keeps its `guard()` → `ErrorState` path; the shell identity silently degrades. Copy failure shows "Copy failed" in the same status node. No error text echoes input.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Incident rate is exact or "—"

For any non-negative integers `incidents` and `traces`, `incidentRate` returns "—" when `traces` is 0, and otherwise `(incidents / traces * 100).toFixed(1) + "%"`.

**Validates: Requirements 2.1**

### Property 2: Trigger bars are complete, sorted and bounded

For any `IncidentCounts`, `triggerBars` returns each of the three triggers exactly once with its input count, counts in non-increasing order, and `max` equal to `Math.max(1, largest count)`, so every `count ≤ max`.

**Validates: Requirements 2.2**

### Property 3: Tokenizer round trip

For any string `s`, the concatenation of `tokenizePython(s)` texts equals `s`, and no token text is empty.

**Validates: Requirements 4.3**

### Property 4: Failed-checkout consequence only from real data

For any `TriggerResult`, `consequence` returns a value iff `http_status >= 500`, `balance_after < balance_before` and `order_count === 0`, and then `charged = balance_before - balance_after`.

**Validates: Requirements 5.4**

## Testing Strategy

Vitest with fast-check (installed), 100 runs per property, tagged `Feature: ui-redesign, Property N`. Examples: `isActive` table; `stepState` over all 16 combinations; `VerdictBanner` tone per verdict (NOT_VERIFIED/INCONCLUSIVE never `ok`); `InvestigationView` with no verification contains no Verdict_Wording; tokenizer tags `def`, `"..."`, `# ...`, `150000` in the real template. Existing tests keep passing unchanged except `lib/contrast.test.ts` (new pair). Playwright (10 tests) is the regression gate; an env-gated `e2e/screenshots.spec.ts` captures the documentation screenshots.
