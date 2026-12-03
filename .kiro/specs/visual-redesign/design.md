# Design Document: visual-redesign

## Overview

A second visual pass over the existing dashboard plus one aggregate read endpoint. The data flow (`lib/api.ts` server fetch with the read key, `lib/bff.ts` browser → BFF, `lib/guard.ts`) is unchanged; one typed call and one response type are added. Server Components stay the default; new client code is leaf-only: a charts module (Recharts, `"use client"`) and the split-out `VerificationPanel`. Stack: Next 16.4 / React 19.3 / Tailwind v4 / TypeScript strict, API FastAPI + SQLAlchemy 2 async on PostgreSQL 16.

## Adopted design-system decisions

Source: `ui-ux-pro-max` (`--design-system --density 7 --variance 7 --motion 6` for "developer observability incident debugging platform dark"; `--domain chart|ux|typography`; `--stack nextjs`), filtered through `ponytail.md`, the workspace steering and the existing tests.

| Area | Adopted |
|---|---|
| Direction | Dark-mode developer tool, JetBrains Mono + IBM Plex Sans (the search's own pairing), graphite layered surfaces, one accent (`brand`) for identity/selection/focus/primary action. Status colors only for status, always with icon + text. |
| Layered surfaces | Keep every `globals.css` token name and value; add `--color-sunken #08090B` (chart/terminal wells, under canvas), `--color-overlay #232833` (drawer, popover, raised chips above raised), `--color-line-strong #3A414D` (card outline vs `line` dividers), `--color-brand-press #E86A10` (primary active). New contrast pairs added to `lib/contrast.test.ts`: fg/fg-muted/fg-subtle/brand/ok/warn/incident/info on `sunken` (16.38/8.32/6.42/7.64/7.84/10.24/7.18/7.89), fg/fg-muted on `overlay` (12.13/6.16), `canvas` on `brand-press` (6.02). |
| Elevation | Depth by surface step + 1 px `line-strong` border, not glow. One soft shadow token for the drawer and the VERIFIED hero only (`shadow-[0_8px_30px_rgba(0,0,0,0.5)]`). No glass, no text-shadow glow (the OLED search suggests glow; rejected per the approved direction). |
| Motion (6/10) | CSS only: 150 ms color/border, 200 ms transform/opacity; chart draw-in and a CSS staggered fade of overview tiles via `animation-delay`; active-nav indicator slides. All gated by the existing global `prefers-reduced-motion` rule. Rejected: GSAP stagger snippet from the dial output (new dependency, motion budget). |
| Density (7/10) | `gap-4` in panels, `gap-6` between sections, `p-4` cards; bento overview grid (varied tile spans), not a uniform 4-card row. |
| Charts | Recharts `3.11.3` (peers satisfied by React 19; also install `react-is@19.3.1` which Recharts needs at runtime). Requests/incidents/latency → Area/Line over time; status classes → horizontal bars sorted desc; verification outcomes → donut (≤5 slices, each labeled, non-color legend); incident rate → single-value donut. Every chart ships `role="img"`, an `aria-label` text summary and a visually-hidden `<table>`. Rejected: Chart.js/ApexCharts (Recharts requested); `<meter>`-only bars for the new charts (needs axes/tooltips). |
| Typography | Page title `text-xl`, section `text-base`, pane `text-sm`, data `text-[13px]`, hashes/ids/numbers mono + `tabular-nums`. Rejected: Space Mono all-mono pairing from the typography search (loses Plex Sans body already self-hosted). |
| Icons | `lucide-react` (installed). No new icon dependency. |
| Images/fonts | No remote assets. Product illustration is an original local SVG React component. |
| Next.js | Server Components default; charts loaded with `next/dynamic` (`ssr:false`) so Recharts stays out of the server bundle; `'use client'` only on interactive leaves. |

## Backend: Activity_API

New route in `services/api/api/reads.py`, mounted under `/api/v1`, `project_id: Reader` dependency, a strict query model, `app.state.clock` for "now".

```python
class ActivityQuery(BaseModel):              # schemas/reads.py
    model_config = ConfigDict(extra="forbid")
    range: Literal["24h", "7d"] = "24h"      # anything else → 422 (R1.7)

@router.get("/overview/activity")
async def get_activity(request, project_id: Reader,
                       q: Annotated[ActivityQuery, Query()]) -> Activity: ...
```

Range config: `24h` → 24 buckets × 1 h; `7d` → 28 buckets × 6 h. `now` is `clock.now()`; the window start is `now - span`, each bucket floored to its size in UTC. Buckets are generated in Python and zero-filled, so empty slots still appear (R1.1). Every query carries `WHERE project_id = :pid AND <ts> >= :start` (R1.6); the existing `idx_traces_last_received_at`, `idx_events_received_at` and `idx_incidents_list`/`opened_at` cover the scans, so **no new migration** is added (checked `tables.py`).

Queries (all `date_trunc`/floor + `GROUP BY` on indexed timestamp columns):
- **requests**: `traces` grouped by bucket on `last_received_at`.
- **incidents**: `incidents` grouped by bucket on `opened_at`; range total of distinct trace incidents = incident count.
- **status classes**: `traces` grouped by `CASE WHEN status IS NULL THEN 'none' ELSE (status/100)||'xx' END` → `1xx..5xx` + `none` (R1.3); a NULL-status trace is never counted as `2xx`.
- **latency**: over `events` where `type='request_end'`, per bucket (and overall) `percentile_cont(0.5|0.95) WITHIN GROUP (ORDER BY (safe_payload->>'duration_ms')::int)` filtered to numeric values, plus `count`; null percentiles when count 0 (R1.4). Uses the stored request_end `duration_ms`, mirroring `_request_end_fields`.
- **verdicts**: `verifications` grouped by `verdict` where `created_at` in window (R1.5).

```python
class Point(BaseModel):      t: AwareDatetime; count: int
class LatencyPoint(BaseModel): t: AwareDatetime; p50: float | None; p95: float | None; count: int
class StatusClassCounts(BaseModel): x1xx:int; x2xx:int; x3xx:int; x4xx:int; x5xx:int; none:int  # aliases "1xx".."5xx"
class VerdictCounts(BaseModel): VERIFIED:int; NOT_VERIFIED:int; INCONCLUSIVE:int
class Activity(BaseModel):
    range: Literal["24h","7d"]; bucket_seconds: int; start: AwareDatetime; end: AwareDatetime
    requests: list[Point]; incidents: list[Point]
    traces_total: int; incidents_total: int; traces_with_incident: int
    status_classes: StatusClassCounts
    latency: list[LatencyPoint]; latency_overall: LatencyPoint
    verdicts: VerdictCounts
```

Mirrored in `lib/types.ts`; `api.activity(range)` added to `lib/api.ts` calling `/overview/activity?range=…`.

## Architecture

```
layout.tsx → AppShell (server identity) → Logo, Tagline, NavLinks (client), MobileNav (client drawer)
  /                 page.tsx → RangeToggle (link), MetricTile×, <Charts.*/> (dynamic, client), TriggerBars, IncidentTable
  /incidents        page.tsx → PageHeader, IncidentTable
  /incidents/[id]   page.tsx → IncidentHeader, CompletenessBanner, TraceExplorer(client), InvestigationPanel(client), VerificationPanel(client)
  /demo             page.tsx → DemoPanel(client) → ProductIllustration, ResultCard
```

Server Components render the pages and fetch through `lib/api.ts` with the read key; charts and the verification panel are client leaves. The API gains one read route; the DB schema is unchanged.

## Components and Interfaces

### Global (`AppShell`, new primitives)
- `components/Logo.tsx`: refined inline-SVG recorder mark (rounded case, record dot, trace waveform) + mono wordmark; add the tagline line "Rewind. Reproduce. Repair." in `text-fg-subtle` under the wordmark on `md+`.
- `components/NavLinks.tsx`: keep `isActive` and `aria-current`; group into a "Monitor" section (Overview, Incidents) and a "Try" section (Playground) with small mono section labels; active indicator is a brand left bar that transitions position.
- `components/MobileNav.tsx` (new client): `<1024px` top bar with a menu button toggling a `role="dialog"` drawer (`bg-overlay`, soft shadow, Escape + backdrop close, focus trap via `inert` on siblings); reuses `NavLinks`. `AppShell` renders the sidebar at `lg+` and `MobileNav` below.
- `components/ui.tsx`: add `PageHeader({eyebrow?, title, actions?})` (breadcrumb/eyebrow + `text-xl` title + actions) and `CARD` (surface + `border-line-strong` + `rounded-lg`). Keep `FOCUS`, `BUTTON`, `BUTTON_PRIMARY` (add `active:bg-brand-press`), `Panel`, `SectionHeader`. `Skeleton` variants match the new chart/card shapes.

### Charts (`components/charts/` — new, client)
One module `Charts.tsx` with `AreaTrend`, `StatusBars`, `VerdictDonut`, `RateDonut`, `LatencyLines`, each a thin Recharts wrapper taking already-typed props and rendering a `ResponsiveContainer` plus a visually-hidden `<table>` summary and `aria-label`. Colors from CSS tokens via `var(--color-…)`. Empty state: when the series is all-zero/empty the component returns the `EmptyChart` text block (R3.4) instead of a chart. Loaded in `page.tsx` with `dynamic(() => import("@/components/charts/Charts").then(m => m.X), { ssr:false, loading: ChartSkeleton })`.

### Overview (`app/page.tsx`)
Server component. Reads `?range` (`7d` or default `24h`), calls `api.overview()`, `api.activity(range)` and `api.incidents({limit:5})` in parallel. `RangeToggle` is two `<Link>`s to `?range=24h|7d` with `aria-pressed`, server-rendered (R3.2). Bento grid (`grid` with `md:grid-cols-6`, varied `col-span`/`row-span`): metric tiles (events, traces, incidents, incident rate from `traces_with_incident/traces_total`) as small tiles; `AreaTrend` requests (wide), incidents (medium); `StatusBars`; `LatencyLines` (p50/p95, distinct line styles); `VerdictDonut`; `RateDonut`; `TriggerBars` (existing); recent incidents table; a prominent playground CTA card. Each chart tile carries its title + text summary (R3.1, R3.3). No invented trends (R3.5).

### Incident workspace (`/incidents`, `IncidentTable`)
`PageHeader` with eyebrow "Incidents" and the count on this page. `IncidentTable` keeps the whole-row/-card link; add relative time ("3m ago" via a new pure `relativeTime(iso, now)` in `lib/format.ts`) beside the absolute UTC, and `active:` press feedback. Empty/error states unchanged.

### Rewind (`TraceExplorer`, `Timeline`, `RewindControls`, `StateDiff`, new `StateCorruption`)
- Display numbering: `Timeline` shows `#${i+1}` as the visible index while keeping `aria-current="step"` and the `onSelect(i)` 0-based contract; `RewindControls` keeps "Step N of M" (already 1-based) and the scrubber (one tick per event). The `?step=` URL value and `parseStep`/`clampStep` stay 0-based (R5.1).
- Event offset: show each event's delta from the first event's `recorded_at` (e.g. "+0 ms", "+9 ms") computed in `lib/rewind.ts` (pure helper `offsetsMs(events)`).
- `StateDiff` keeps `pre → post` rows; the pane title becomes "Recorded state at step N" (N = Display_Step). A new `StateCorruption` block renders above the table when a row has numeric `balance` that decreased with `order_count` unchanged (R5.3): shows pre, post and the difference from that snapshot only. Helper `detectCorruption(pre, post)` in `lib/diff.ts` with a unit/property test.

### Investigation (`InvestigationPanel`) and Verification (`VerificationPanel` — split out)
`InvestigationPanel.tsx` keeps `stepState`, `requestTest`, `failingAssertion`, the Analysis and Test panels, and the stepper, but the Verify region moves to a new `components/VerificationPanel.tsx` that re-exports `VerdictBanner` and `failingAssertion` (so existing imports in the test file resolve). `InvestigationPanel` renders `<VerificationPanel .../>` in the same place, so `app/incidents/[id]/page.tsx` is unchanged.
- Analysis: hypothesis card keeps the exact text "Hypothesis (evidence-based, not a confirmed diagnosis)"; confidence as a 3-segment indicator (low/med/high) with a text label; source chip + card border differ for `llm` ("AI", `Sparkles`, info border) vs `rules` ("Rule-based fallback", `ListChecks`, neutral) (R6.1, R6.2). Evidence as cards each with Display_Step and a `?step=<index>` link; unknown ids plain text (R6.3) — the existing `<li class="break-all font-mono text-[13px]">${id}</li>` markup for unknown ids is preserved (unit test pins it).
- Test: `CodeBlock` gains a file tab ("test_checkout_v1.py") and a non-selectable line-number gutter (`aria-hidden`, `user-select-none`), keeping exactly one `<pre>` and the two hash `<dd>`s, Copy and Download (R6.4).
- `VerificationPanel`: VERIFIED hero (ok tone, `ShieldCheck`, soft shadow, headline "Verified" in an `<h3 class="…text-2xl…text-ok">`); NOT_VERIFIED "Not verified" incident tone `ShieldX`; INCONCLUSIVE warn `CircleHelp` — matching the existing `VerdictBanner` tests. Buggy/fixed `RunCard`s side by side; a new balance panel: expected = `test.fixture.initial_balance`; buggy actual parsed by `assertionBalances(line)` from the failing assertion `assert <actual> == <expected>` only when `<expected> === expected`; fixed = "Assertion held (balance == expected)" when its outcome is PASS, else "Not available" (R7.2, R7.3). Duration comparison from `buggy.duration_ms`/`fixed.duration_ms`. Raw output moves into `<details>` (R7.4). Scope text, "Applies to artifact …", both hashes once each, both `code_sha256`, and "Recorded run · …" when `!replay_enabled` are preserved (R7.5). No Verdict_Wording before a verification exists (R7.6).

### Playground (`DemoPanel`, `ProductIllustration`)
Product page: `components/ProductIllustration.tsx` (new, original SVG of a flight-recorder-styled wireless headphone) + name/description/price and wallet balance, pre-checkout values tagged "Scenario"/"Expected" (R8.1); keep `SCENARIO` constants with the `db.py`/`demo.py` source comment. Developer controls panel keeps the Scenario/Variant radios unchanged. `ResultCard` shows a success state (status < 500 and `order_count > 0`) or a failure state (status ≥ 500) built from `TriggerResult` only; `consequence(result)` is unchanged and drives the "Charged Rp X, no order created, HTTP N" callout (R8.2, R8.3). Trace/incident links and real trigger/reset calls unchanged; no Verdict_Wording (R8.4).

## Data Models

No change to existing API types. New: `Activity` and its parts (above) in `schemas/reads.py` + `lib/types.ts`; UI-only `Range = "24h" | "7d"`. New pure helpers: `relativeTime`, `assertionBalances`, `detectCorruption`, `offsetsMs`.

## Error handling

Unchanged: every page keeps `guard()` → `ErrorState`; shell identity degrades silently. Charts render their own empty state, never throw on empty data. The Activity_API returns the standard error body for 401/422. No error text or log echoes input values.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — a formal statement about what the system should do.*

### Property 1: Buckets are complete, ordered and zero-filled

For any Range and any set of stored rows, the Activity_API returns exactly the Range's bucket count in ascending time order, each bucket start aligned to the bucket size, and a bucket with no rows has count 0.

**Validates: Requirements 1.1, 1.6**

### Property 2: Status classes partition traces

For any set of traces in range, the six status-class counts sum to the in-range trace total, and a trace with NULL status is counted only under `none`.

**Validates: Requirements 1.3**

### Property 3: Range validation is total

For any `range` value, the Activity_API returns 200 with a valid body when the value is `24h`, `7d` or absent, and 422 otherwise or when any unknown parameter is present.

**Validates: Requirements 1.7**

### Property 4: Display numbering is a stable offset of the internal step

For any event list and any selected internal step `i` (0-based), the visible Display_Step is `i + 1`, while the `?step=` value, `aria-current="step"` target and `onSelect` argument remain `i`.

**Validates: Requirements 5.1**

### Property 5: State-corruption detection is exact

For any pre/post snapshot, `detectCorruption` returns a value iff `balance` is numeric in both, `post.balance < pre.balance`, and `order_count` is equal (or absent) in both; then its difference equals `pre.balance - post.balance`.

**Validates: Requirements 5.3**

### Property 6: Balances come only from real evidence

For any run output, `assertionBalances` returns an `{actual, expected}` pair iff the output contains a line `assert <int> == <int>`, and the Verification_Panel shows a buggy actual only when that parsed `expected` equals the fixture `initial_balance`; otherwise it shows "Not available".

**Validates: Requirements 7.2, 7.3**

### Property 7: Failed-checkout consequence only from real data

For any `TriggerResult`, `consequence` returns a charge iff `http_status >= 500`, `balance_after < balance_before` and `order_count === 0`, with `charged = balance_before - balance_after`.

**Validates: Requirements 8.3**

## Testing Strategy

- **Backend** (`tests/integration/test_activity.py`, real PostgreSQL on 55432): zero-fill and per-bucket counts; status classes incl. `none` and no false `2xx`; latency p50/p95 vs a hand-computed example and null on empty; verdict counts; range 422 and unknown-param 422; 401 for missing/`bbk_` key; cross-project isolation (B sees none of A); rows older than the window excluded. Hypothesis covers Properties 1–3 where practical.
- **Frontend** (Vitest + fast-check, 100 runs, tagged `Feature: visual-redesign, Property N`): Properties 4–7 as unit/property tests; existing `InvestigationPanel`, `DemoPanel`, `format`, `contrast` tests kept, extended only where a task says so (new contrast pairs; `VerdictBanner`/`failingAssertion` re-exported from `VerificationPanel`; Test region still one `<pre>` and two hash `<dd>`s; each hash and "Verified" once in Verify; no Verdict_Wording without a verification).
- **E2E**: the existing 5 Playwright specs are the regression gate (a11y, demo-flow, escaping, investigation, no-keys); `screenshots.spec.ts` is extended to desktop + mobile full-page captures of every page.
