# Implementation Plan: visual-redesign

## Overview

Python 3.12 FastAPI + SQLAlchemy 2 async on PostgreSQL 16 for the one new read endpoint; TypeScript strict, Next 16.4 App Router, Tailwind v4, Vitest + fast-check, Playwright for the dashboard. Wave 0 builds disjoint foundations (backend aggregates, the typed client, and tokens/primitives/shell). Wave 1 rebuilds the page surfaces in parallel on disjoint files. The overview depends on the charts module, so it is its own wave. The final wave is the build/compose/Playwright/pytest gate with screenshots.

File ownership is explicit per task; no two tasks in the same wave write the same file. Every frontend task ends with `npx vitest run`, `npx tsc --noEmit` and `npx eslint .` passing in `apps/dashboard`. The backend task ends with targeted pytest (`BLACKBOX_TEST_DATABASE_URL=postgresql+asyncpg://blackbox:blackbox_test@localhost:55432/blackbox_test`), `ruff check`, `ruff format --check` and `mypy`. Selectors the existing e2e/vitest specs rely on stay valid unless a task names the exact assertion to change.

## Tasks

- [x] 1. Backend Activity_API
  - `services/api/api/schemas/reads.py`: add `ActivityQuery` (`model_config extra="forbid"`, `range: Literal["24h","7d"] = "24h"`) and the response models `Point`, `LatencyPoint`, `StatusClassCounts` (aliases `1xx`..`5xx`, field `none`), `VerdictCounts`, `Activity`
  - `services/api/api/reads.py`: add `GET /overview/activity` with `project_id: Reader` and `Annotated[ActivityQuery, Query()]`; compute 24 buckets × 1 h (`24h`) or 28 × 6 h (`7d`) from `app.state.clock.now()`, floored to bucket size in UTC, zero-filled in Python; per-bucket traces by `last_received_at`, incidents by `opened_at`; range totals incl. `traces_with_incident`; status classes from `traces.status` (`CASE … status/100 || 'xx'`, NULL → `none`); latency per bucket and overall via `percentile_cont(0.5|0.95)` over numeric `request_end` `safe_payload->>'duration_ms'` with sample count and null on empty; verdict counts from `verifications.verdict` where `created_at` in window; every query `WHERE project_id = :pid` and `>= start`
  - Confirm no migration is needed (reuse `idx_traces_last_received_at`, `idx_events_received_at`, incidents `opened_at` indexes); add one only if an `EXPLAIN` shows a seq scan on a large table
  - `tests/integration/test_activity.py` (new): bucket zero-fill and counts; status classes incl. `none` and no false `2xx`; latency p50/p95 vs a hand-computed sample and null on empty bucket; verdict counts; `range` 422 and unknown-param 422; 401 for missing key and for a `bbk_` key; project B sees none of A's data; rows older than the window excluded. Hypothesis for Properties 1–3 (`Feature: visual-redesign, Property 1/2/3`, `HYPOTHESIS_PROFILE=ci` 200 / local 50)
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8_

- [x] 2. Typed activity client
  - `apps/dashboard/lib/types.ts`: add `Range` and the `Activity` types mirroring the API models
  - `apps/dashboard/lib/api.ts`: add `activity: (range: Range) => call<Activity>("api", \`/overview/activity?range=${range}\`)`; no key reaches the browser (server-only module, unchanged)
  - `apps/dashboard/lib/api.test.ts`: add a case asserting the `activity` call targets `/api/v1/overview/activity?range=…` with the bearer header
  - _Requirements: 1.1, 2.3_

- [x] 3. Tokens, primitives, shell and shared helpers
  - `app/globals.css`: add `--color-sunken #08090B`, `--color-overlay #232833`, `--color-line-strong #3A414D`, `--color-brand-press #E86A10`; keep every existing token name and value
  - `lib/contrast.test.ts`: add the new pairs (fg/fg-muted/fg-subtle/brand/ok/warn/incident/info on `sunken`; fg, fg-muted on `overlay`; canvas on `brand-press`) with the ratios in design.md (intentional test change)
  - `components/ui.tsx`: add `PageHeader({eyebrow?, title, actions?})` and `CARD`; add `active:bg-brand-press` to `BUTTON_PRIMARY`; keep `FOCUS`, `BUTTON`, `Panel`, `SectionHeader`
  - `components/Logo.tsx`: refined recorder mark + wordmark + tagline "Rewind. Reproduce. Repair." (`aria-hidden` mark)
  - `components/NavLinks.tsx`: keep `isActive`/`aria-current`; add "Monitor"/"Try" section labels and a sliding brand active indicator
  - `components/MobileNav.tsx` (new, client): `<lg` top bar + menu button toggling a `role="dialog"` drawer (`bg-overlay`, Escape + backdrop close, focus trap); reuses `NavLinks`
  - `components/AppShell.tsx`: sidebar at `lg+`, `MobileNav` below; keep `guard()`→`api.overview()` identity, the skip link, `main#main`, the "Demo environment" chip
  - `components/Skeleton.tsx`: variants matching the new card/chart shapes
  - `lib/format.ts`: add pure `relativeTime(iso, now)`; `lib/format.test.ts`: examples for relative time
  - `components/NavLinks.test.ts`: keep the `isActive` table
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

- [x] 4. Charts module
  - `apps/dashboard/package.json`: add `recharts` `3.11.3` and `react-is` `19.3.1` (verified peers against React 19.3 with `npm view`); run `npm install`
  - `components/charts/Charts.tsx` (new, `"use client"`): `AreaTrend`, `LatencyLines` (p50/p95 distinct line styles), `StatusBars` (sorted desc), `VerdictDonut`, `RateDonut`; each wraps `ResponsiveContainer`, uses `var(--color-…)`, has a tooltip, `role="img"` + `aria-label` summary and a visually-hidden `<table>`; an all-zero/empty series renders the `EmptyChart` text block ("No requests recorded in this range")
  - `components/charts/Charts.test.tsx` (new): each component with empty data renders its empty text and no chart SVG
  - _Requirements: 3.3, 3.4_

- [x] 5. Incident list
  - `components/IncidentTable.tsx`: keep whole-row/-card single link, trigger, `METHOD route`, HTTP status, completeness; add `relativeTime` beside the absolute UTC and `active:` press feedback
  - `app/incidents/page.tsx`: `PageHeader` eyebrow "Incidents" with the page count; empty and error states unchanged
  - _Requirements: 4.1, 4.2_

- [x] 6. Rewind
  - `components/Timeline.tsx`: show `#${i+1}` as the visible index while keeping `aria-current="step"`, `onSelect(i)` 0-based and per-type icons
  - `components/RewindControls.tsx`: keep "Step N of M" and the scrubber (one tick per event)
  - `lib/rewind.ts`: add pure `offsetsMs(events)` (delta from first `recorded_at`); keep `parseStep`/`clampStep` 0-based; `lib/rewind.test.ts`: `offsetsMs` examples
  - `components/EventInspector.tsx`: show each event's `+N ms` offset
  - `lib/diff.ts`: add pure `detectCorruption(pre, post)`; `lib/diff.test.ts`: Property 5 (`Feature: visual-redesign, Property 5`, fast-check 100 runs)
  - `components/StateDiff.tsx`: keep `pre → post` rows; pane uses "Recorded state at step N" (1-based)
  - `components/StateCorruption.tsx` (new): callout above the table from `detectCorruption` (pre, post, difference)
  - `components/TraceExplorer.tsx`: render `StateCorruption`, pass the 1-based title, Property 4 numbering; `components/IncidentHeader.tsx`: keep all texts, refine hierarchy
  - `lib/rewind.test.ts` / new unit: Property 4 (display numbering is `i+1` while URL/aria/onSelect stay `i`)
  - _Requirements: 5.1, 5.2, 5.3, 5.4_

- [x] 7. Investigation and verification
  - `components/VerificationPanel.tsx` (new, client): move the Verify region here; re-export `VerdictBanner` and `failingAssertion` (so `InvestigationPanel.test.tsx` imports still resolve); VERIFIED success hero (ok, `ShieldCheck`, `<h3 … text-2xl … text-ok>Verified`), NOT_VERIFIED (`border-incident`, "Not verified"), INCONCLUSIVE (`border-warn`); buggy/fixed `RunCard`s side by side; balance panel from `assertionBalances(line)` (actual only when parsed expected equals fixture `initial_balance`, else "Not available"; fixed "Assertion held (balance == expected)" on PASS); duration comparison from `duration_ms`; raw output in `<details>`; scope, "Applies to artifact …", both hashes once, both `code_sha256`, "Recorded run · …" when `!replay_enabled`
  - `components/InvestigationPanel.tsx`: keep `stepState`, `requestTest`, the stepper, Analysis and Test panels; hypothesis card keeps exact "Hypothesis (evidence-based, not a confirmed diagnosis)"; 3-segment confidence indicator; `llm`→"AI"/`Sparkles`/info border vs `rules`→"Rule-based fallback"/`ListChecks`; evidence cards with Display_Step + `?step=<index>` link, unknown ids keep `<li class="break-all font-mono text-[13px]">{id}</li>`; render `<VerificationPanel/>` in the Verify slot so `app/incidents/[id]/page.tsx` is unchanged
  - `components/CodeBlock.tsx`: add a file tab "test_checkout_v1.py" and an `aria-hidden` `user-select-none` line-number gutter; keep exactly one `<pre>`, Copy and Download
  - `components/InvestigationPanel.test.tsx`: update imports to pull `VerdictBanner`/`failingAssertion` from `@/components/VerificationPanel`; keep every assertion intent — Test region still one `<pre>` and two hash `<dd>`s; each hash and "Verified" once in the Verify region; no Verdict_Wording in any state without a verification; add Property 6 (`Feature: visual-redesign, Property 6`, fast-check 100 runs) for `assertionBalances`
  - _Requirements: 6.1, 6.2, 6.3, 6.4, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_

- [x] 8. Playground
  - `components/ProductIllustration.tsx` (new): original locally-bundled SVG (flight-recorder-styled wireless headphone), `aria-hidden`
  - `components/DemoPanel.tsx`: product page with the illustration, name, description, price, wallet balance; pre-checkout values tagged "Scenario"/"Expected"; keep `SCENARIO` constants + `db.py`/`demo.py` comment and the Scenario/Variant radios; `ResultCard` shows a success state (status < 500 and `order_count > 0`) or failure state (status ≥ 500) from `TriggerResult`; keep `consequence` and the "Charged Rp X, no order created, HTTP N" callout; keep trace/incident links and real trigger/reset
  - `app/demo/page.tsx`: eyebrow "Interactive playground", h1 "Checkout demo", no Verdict_Wording
  - `components/DemoPanel.test.ts`: keep Property 7 (`consequence`) and add a case for the success/failure result split
  - _Requirements: 8.1, 8.2, 8.3, 8.4_

- [x] 9. Overview page
  - `app/page.tsx`: read `?range` (`7d` else `24h`), server-render a `RangeToggle` of two `<Link>`s with `aria-pressed`; call `api.overview()`, `api.activity(range)`, `api.incidents({limit:5})` in parallel; bento grid (`md:grid-cols-6`, varied spans) with metric tiles (events, traces, incidents, incident rate from `traces_with_incident/traces_total`), `AreaTrend` requests + incidents, `StatusBars`, `LatencyLines`, `VerdictDonut`, `RateDonut`, `TriggerBars`, recent incidents table and a playground CTA; charts via `dynamic(import("@/components/charts/Charts"), { ssr:false, loading: ChartSkeleton })`; each chart tile has a title + text summary; no invented trends; keep the existing empty state
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

- [x] 10. Final verification, screenshots and docs
  - `apps/dashboard`: `npx vitest run`, `npx tsc --noEmit`, `npx eslint .`, `npm run build`
  - Repo root: `docker compose build dashboard api`, `docker compose up -d`; `docker compose restart dashboard` if the BFF demo limiter returns 429
  - Backend: run `tests/integration/test_activity.py` against the test DB on 55432
  - `npx playwright test`: all existing specs pass (a11y, demo-flow, escaping, investigation, no-keys)
  - `e2e/screenshots.spec.ts`: capture DESKTOP (1440×900, full page) and MOBILE (375×812, full page) of overview, incidents, incident-detail, investigation, verification, playground and playground result into `docs/screenshots/` with `-mobile` suffixes; assert no horizontal scroll on every mobile capture
  - Inspect every PNG, run a visual quality review against design.md (overlap, clipping, empty chart areas, contrast, misalignment), fix defects and re-capture; update `docs/kiro-usage.md` honestly (prompt, decisions, artifacts, outcome)
  - _Requirements: 2.6, 9.1, 9.2_

## Notes

- No task is optional; test sub-bullets are part of their task.
- Wave 0 tasks (1, 2, 3) write disjoint file sets (backend `services/api` + `test_activity.py`; `lib/types.ts`/`lib/api.ts`/`lib/api.test.ts`; everything else).
- `InvestigationPanel.tsx` and the new `VerificationPanel.tsx` are owned by one task (7) to keep that file single-owner; `app/incidents/[id]/page.tsx` stays unchanged because `InvestigationPanel` still renders the Verify region.
- The overview (task 9) is sequenced after the charts module (task 4) because it imports it.
- Screenshots, the full Playwright run and the integration tests need the Compose stack; verify can take up to ~90 s.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2", "3"] },
    { "id": 1, "tasks": ["4", "5", "6", "7", "8"] },
    { "id": 2, "tasks": ["9"] },
    { "id": 3, "tasks": ["10"] }
  ]
}
```
