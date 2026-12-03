# Implementation Plan: ui-redesign

## Overview

TypeScript strict, Next.js 16 App Router, Tailwind v4, Vitest + fast-check, Playwright, all in `apps/dashboard`. Tokens and primitives first, then the shell and the highlighter, then the pages in parallel (no shared files), then full verification with screenshots. No new dependency, no BFF or `lib/api.ts`/`lib/bff.ts`/`lib/types.ts` change, no mock data.

Every task ends with `npx vitest run`, `npx tsc --noEmit` and `npx eslint .` passing in `apps/dashboard`. Selectors the e2e specs rely on stay valid: region names "Timeline" (group), "Event", "State…", "Analysis", "Test", "Verify", "Buggy run", "Fixed run"; heading "Checkout demo", "Incident", "Trace"; radios "Failure…", "Buggy…"; buttons "Run checkout", "Next step", "Analyze incident", "Generate test", "Reproduce & verify"; checkbox "I approve this invariant"; link "View incident…"; `<header>` texts "HTTP 5xx", "500", "Complete", `METHOD route`; state rows `balance` / `order_count` with `pre → post` text; one `<pre>` and two hash `<dd>`s in "Test"; each hash and "Verified" once in "Verify". No Verdict_Wording on `/demo` or on an incident before verification. A test is changed only where a task says so.

## Tasks

- [x] 1. Tokens and shared primitives
  - `app/globals.css`: add `--color-brand-hover: #FF9142`; keep every existing token name and value
  - `lib/contrast.test.ts`: add pairs `["canvas", "brand-hover", 4.5, 8.69]` and `["brand-hover", "surface", 3, 8.1]` (intentional test change)
  - `components/ui.tsx` (new): `FOCUS`, `BUTTON`, `BUTTON_PRIMARY`, `Panel`, `SectionHeader` as in the design
  - Restyle in place without changing text or roles: `components/EmptyState.tsx`, `ErrorState.tsx`, `Skeleton.tsx`, `Pager.tsx`, `MetricTile.tsx` (`value: number | string`; strings render as given, numbers keep `toLocaleString`); they import `FOCUS`/`BUTTON` from `ui.tsx`
  - _Requirements: 1.5_

- [x] 2. App shell with logo, active nav and project identity
  - `components/Logo.tsx` (new): inline flight-recorder SVG mark, `aria-hidden`, plus mono wordmark "BlackBox"
  - `components/NavLinks.tsx` (new, client): Overview / Incidents / Playground with lucide icons, exported `isActive(href, path)`, `aria-current="page"` and brand left bar on the active link; links `min-h-11 md:min-h-8`
  - `components/AppShell.tsx`: async server component; `guard()` then `api.overview()`; on success project name and warn-toned "Demo environment" badge when `is_demo`; nothing on failure; keep the skip link and `main#main`
  - `components/NavLinks.test.ts` (new): `isActive` table for `/`, `/incidents`, `/incidents/<uuid>`, `/traces/<uuid>`, `/demo`
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.6_

- [x] 3. Python highlighter and code block
  - `lib/highlight.ts` (new): `tokenizePython` as in the design
  - `components/CodeBlock.tsx` (new, client): one `<pre><code>` of token spans (no `dangerouslySetInnerHTML`), Copy button with `role="status"` "Copied" / "Copy failed", Download button taking an `onDownload` callback; buttons use `BUTTON` and `FOCUS`
  - `lib/highlight.test.ts` (new): Property 3 (`Feature: ui-redesign, Property 3`, fast-check, 100 runs); example over the real `checkout_v1` template text tagging `def`, `import`, a string, a comment and `150000`
  - _Requirements: 4.3_

- [x] 4. Overview page
  - `lib/format.ts`: add `incidentRate` and `triggerBars` as in the design
  - `components/TriggerBars.tsx` (new, server): `<dl>` with icon, label, count text and `aria-hidden` `<meter>` per trigger
  - `app/page.tsx`: header with project, events total and latest event; four metric tiles (Traces, Incidents, Incident rate, Incomplete traces) with API 24 h details; TriggerBars; recent incidents via `IncidentTable compact`; existing empty state kept; no activity chart
  - `lib/format.test.ts`: Property 1 and Property 2 (fast-check, 100 runs each), plus `incidentRate(0, 0) === "—"` and `incidentRate(1, 3) === "33.3%"`
  - _Requirements: 2.1, 2.2, 2.3, 2.4_

- [x] 5. Incident list
  - `components/IncidentTable.tsx`: one link per row stretched over the row (`relative` `<tr>`, `after:absolute after:inset-0`), hover `bg-raised`, `focus-within` outline; mobile card is the same single link; link `href` and text unchanged
  - `app/incidents/page.tsx`: `SectionHeader` title and count of items on this page from the response; empty and error states unchanged
  - _Requirements: 3.1_

- [x] 6. Incident detail, timeline and state comparison
  - `components/IncidentHeader.tsx`: three-line hierarchy from the design inside the same `<header>`; all texts kept, including trace-mode "Trace" h1 and "View incident …" link
  - `components/CompletenessBanner.tsx`: add the "Evidence may be missing…" sentence; role and anomaly list unchanged
  - `components/TraceExplorer.tsx`: panes use `Panel` with the same `aria-label`s; keep `role="group"` on Timeline and the `lg:grid-cols-3` / single-column stacking
  - `components/Timeline.tsx`: per-type lucide icon and rail; `ol > li > button[aria-current=step]` and its text unchanged; keep `transition-colors`
  - `components/RewindControls.tsx`: "Step N of M" text, buttons `size-11 md:size-8`, labels unchanged
  - `components/EventInspector.tsx`: Identity / Timing / Payload grouping; payload `<pre>` gets `FOCUS`
  - `components/StateDiff.tsx`: change badge and `warn` left border on changed rows; `{pre} → {post}` text and row `<th>` first unchanged
  - _Requirements: 3.2, 3.3, 3.4, 3.5_

- [x] 7. Investigation stepper and verification proof
  - `components/InvestigationPanel.tsx`: exported `stepState(inv, approved)`; progress `<ol aria-label="Investigation progress">` with "Step N of 4"; regions keep names "Analysis", "Test", "Verify" via `Panel`; AI vs "Rule-based fallback" source chips; dashed "Suggested fix · Advisory, not applied" box; evidence `<li>` markup unchanged; `CodeBlock` for `test.code` (single `<pre>` in "Test"); exported `VerdictBanner` holding the badge, scope, "Applies to artifact …" and hashes once each; `RunCard` terminal panels side by side; "Recorded run · …" kept; pending-step hints contain no Verdict_Wording
  - `components/InvestigationPanel.test.tsx` (new cases only): `stepState` over all 16 combinations; `VerdictBanner` tone per verdict (NOT_VERIFIED and INCONCLUSIVE never `ok` and never `ShieldCheck`); `InvestigationView` without verification, in every other state, matches no Verdict_Wording regex from `e2e/demo-flow.spec.ts`; one `<pre>` in the Test section
  - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7_

- [x] 8. Interactive playground
  - `components/DemoPanel.tsx`: `SCENARIO` constants with source comment; product card with "Scenario"-tagged price and starting balance and primary "Run checkout"; "Developer controls" `Panel` holding the unchanged Scenario and Variant radio groups; `ResultCard` from `TriggerResult` only; exported `consequence(result)` callout; existing status line, timeout, error, reset and trace links kept
  - `app/demo/page.tsx`: eyebrow "Interactive playground", h1 "Checkout demo", intro text without Verdict_Wording
  - `components/DemoPanel.test.ts` (new): Property 4 (fast-check, 100 runs)
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

- [x] 9. Final verification and screenshots
  - In `apps/dashboard`: `npx vitest run`, `npx tsc --noEmit`, `npx eslint .`, `npm run build`
  - Repo root: `docker compose build dashboard`, `docker compose up -d`; if a demo trigger returns 429 from the BFF limiter, `docker compose restart dashboard`
  - `npx playwright test`: all 10 existing tests pass
  - `e2e/screenshots.spec.ts` (new, skipped unless `SCREENSHOTS=1`): runs failure/buggy through `/demo`, then at 1440×900 writes `docs/screenshots/overview.png`, `incidents.png`, `incident-detail.png` (last step), `investigation.png` (after analyze + generate), `verification.png` (after verify), `playground.png`; at 375×800 writes `incident-mobile.png` and asserts no horizontal scroll; run with `SCREENSHOTS=1 npx playwright test e2e/screenshots.spec.ts`
  - Delete `docs/screenshots/demo.png` (replaced by `playground.png`); update the screenshot table in `docs/kiro-usage.md` and add the session entry (prompt, decisions, artifacts, outcome)
  - _Requirements: 1.5, 1.6, 4.7, 5.5_

## Notes

- No task is optional.
- Tasks 4 to 8 touch disjoint files and can run in parallel after tasks 1 to 3.
- Overview has no activity chart: `GET /overview` returns totals and 24 h counts only.
- Screenshots and the full Playwright run need the Compose stack; the verify step can take up to ~90 s.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2", "3"] },
    { "id": 2, "tasks": ["4", "5", "6", "7", "8"] },
    { "id": 3, "tasks": ["9"] }
  ]
}
```
