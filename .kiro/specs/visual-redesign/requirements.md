# Requirements Document

## Introduction

A second, substantial visual redesign of the dashboard (`apps/dashboard`) on top of `ui-redesign`, plus one project-scoped aggregate read endpoint that feeds charts. The goal is a polished developer observability product with the Flight Recorder identity ("Rewind. Reproduce. Repair."), graphite layered surfaces and recorder-orange `#FF7A1A`. Every number shown comes from a stored record, an API/BFF response, or a scenario constant labeled as such. BFF routes, key handling, project isolation, sandbox isolation and text-only rendering are unchanged. No Incident Explorer Phase 4 feature and no arbitrary replay.

## Glossary

- **Dashboard**: The Next.js app in `apps/dashboard`.
- **Activity_API**: `GET /api/v1/overview/activity` in `services/api/api/reads.py`.
- **Range**: The query value `24h` (24 buckets of 1 h) or `7d` (28 buckets of 6 h).
- **Bucket**: One fixed time slot of a Range, aligned to the bucket size in UTC.
- **Reader_Key**: A `bbr_` project read key accepted by `require_reader`.
- **App_Shell**: Sidebar, mobile drawer and page frame (`components/AppShell.tsx`).
- **Overview_Page**: `/`. **Incident_List**: `/incidents`. **Incident_Page**: `/incidents/{id}` and `/traces/{id}`.
- **Investigation_Panel**: Regions "Analysis" and "Test" (`components/InvestigationPanel.tsx`).
- **Verification_Panel**: Region "Verify" (`components/VerificationPanel.tsx`).
- **Playground**: `/demo` (`components/DemoPanel.tsx`).
- **Display_Step**: The 1-based step number shown to users; the `?step=` value and internal index stay 0-based.
- **Verdict_Wording**: Text matching `/verified/i` or `/\b(bug|issue|it|is|was|been|now)\s+fixed\b/i`.

## Requirements

### Requirement 1: Activity aggregates

**User Story:** As a developer, I want time-bucketed project activity, so that the overview can chart real traffic, failures, latency and verification outcomes.

#### Acceptance Criteria

1. WHEN a Reader_Key calls the Activity_API with `range` `24h`, `7d` or no `range`, THE Activity_API SHALL return every Bucket of that Range in time order, with zero counts for Buckets that hold no rows.
2. THE Activity_API SHALL count per Bucket the traces by `last_received_at` and the incidents by `opened_at`, and SHALL return range totals of traces, incidents and traces that have an incident.
3. THE Activity_API SHALL return trace counts per recorded status class `1xx`, `2xx`, `3xx`, `4xx`, `5xx` and `none`, where `none` counts traces whose `status` is NULL.
4. THE Activity_API SHALL return per Bucket and for the whole Range the p50 and p95 of the recorded Request_End `duration_ms` (continuous percentile) and the sample count, with null percentiles WHEN the sample count is 0.
5. THE Activity_API SHALL return the count of verifications per verdict `VERIFIED`, `NOT_VERIFIED`, `INCONCLUSIVE` whose `created_at` lies in the Range.
6. THE Activity_API SHALL filter every query by the authenticated `project_id` and SHALL exclude rows older than the first Bucket start.
7. IF `range` has any other value or an unknown query parameter is sent, THEN THE Activity_API SHALL respond 422 with the standard error body.
8. IF the bearer key is missing, invalid or an ingestion (`bbk_`) key, THEN THE Activity_API SHALL respond 401.

### Requirement 2: Identity, shell and design system

**User Story:** As a developer, I want a distinctive, consistent product frame, so that BlackBox feels like a premium tool and I always know where I am.

#### Acceptance Criteria

1. THE App_Shell SHALL show the logo mark, the "BlackBox" wordmark, the tagline "Rewind. Reproduce. Repair.", sectioned navigation with icons, an active indicator with `aria-current="page"`, the project identity with a "Demo environment" chip WHEN `is_demo` is true, and a playground entry.
2. WHILE the viewport is narrower than 1024 px, THE App_Shell SHALL show a top bar with a menu button that opens the navigation in a modal drawer closable with Escape.
3. THE Dashboard SHALL keep every existing color token name and value, and every color token pair used for text or controls SHALL meet WCAG AA as checked by `lib/contrast.test.ts`.
4. THE Dashboard SHALL give every focusable element a visible 2 px brand outline on `:focus-visible`.
5. WHILE `prefers-reduced-motion: reduce` is set, THE Dashboard SHALL run transitions and animations with 0 s duration.
6. WHILE the viewport is 375 px wide, THE Dashboard SHALL show every page without horizontal page scroll.

### Requirement 3: Overview

**User Story:** As a developer, I want a rich project health view, so that I can see traffic, failures and proof at a glance.

#### Acceptance Criteria

1. THE Overview_Page SHALL show, from the Activity_API for the selected Range, requests over time, incidents over time, the incident rate (traces with an incident ÷ traces), the status class distribution, p50/p95 latency over time and the verification outcome distribution, plus incidents by trigger and recent incidents from the existing endpoints.
2. WHEN the URL has `?range=7d`, THE Overview_Page SHALL render the 7 d Range on the server; for any other value it SHALL render `24h`.
3. THE Overview_Page SHALL give every chart a visible title, axis or legend labels, a tooltip, and a text summary of its values for assistive technology.
4. IF a chart's Range has no data, THEN THE Overview_Page SHALL show a text empty state in the chart's place, such as "No requests recorded in this range".
5. THE Overview_Page SHALL show only stored or derived values, with no percent change, trend arrow or connectivity claim.

### Requirement 4: Incident workspace

**User Story:** As a developer, I want to scan incidents quickly, so that I can open the right one.

#### Acceptance Criteria

1. THE Incident_List SHALL show per incident the trigger, open state, `METHOD route`, HTTP status, trace completeness and the opened time both relative and as absolute UTC.
2. THE Incident_List SHALL make each row (desktop) and card (mobile) one link with hover, press and focus states, and SHALL keep the existing empty and error states.

### Requirement 5: Rewind

**User Story:** As a developer, I want to replay the recorded steps of a failing request, so that I can see where business state went wrong.

#### Acceptance Criteria

1. THE Incident_Page SHALL show every Display_Step number 1-based while keeping the 0-based `?step=` value, keyboard behavior and `aria-current="step"`.
2. THE Incident_Page SHALL show first/previous/next/last controls, a scrubber with one marker per recorded event, and each event's offset from the first event's `recorded_at`.
3. WHEN the selected snapshot shows a numeric `balance` that decreased while `order_count` is unchanged, THE Incident_Page SHALL show a "State corruption" callout with the pre value, post value and difference from that snapshot.
4. THE Incident_Page SHALL describe state as "Recorded state at step N" and SHALL keep each state row's `pre → post` text.

### Requirement 6: Investigation

**User Story:** As a developer, I want a guided path from hypothesis to test, so that I can trust what the test asserts.

#### Acceptance Criteria

1. THE Investigation_Panel SHALL show the analysis as a hypothesis card labeled "Hypothesis (evidence-based, not a confirmed diagnosis)" with a three-level confidence indicator from the stored `confidence`.
2. THE Investigation_Panel SHALL render AI analyses (source `llm`) and "Rule-based fallback" analyses (source `rules`) with distinct labels, icons and border styles.
3. THE Investigation_Panel SHALL show each evidence event as a card with its Display_Step and a link to `?step=<0-based index>`, and unknown event ids as plain text.
4. WHEN a test artifact exists, THE Investigation_Panel SHALL show the pytest code in one `<pre>` with a file tab, line numbers that are not copied, syntax highlighting, and Copy and Download buttons.

### Requirement 7: Verification proof

**User Story:** As a judge, I want before/after proof that is honest about its scope, so that I can believe the result.

#### Acceptance Criteria

1. WHEN the stored verdict is VERIFIED, THE Verification_Panel SHALL show an ok-toned success hero; WHEN the verdict is NOT_VERIFIED or INCONCLUSIVE, THE Verification_Panel SHALL show an incident- or warn-toned hero with no success icon.
2. THE Verification_Panel SHALL show the expected balance from the artifact fixture `initial_balance`, the buggy actual balance parsed from a failing assertion `assert <actual> == <expected>` whose expected equals that fixture value, and for a passing fixed run "Assertion held (balance == expected)".
3. IF the fixture value, the parsed assertion or the passing outcome is absent, THEN THE Verification_Panel SHALL show "Not available" for that value.
4. THE Verification_Panel SHALL show buggy and fixed runs side by side with outcome, exit code and a duration comparison from `duration_ms`, and the raw output in a collapsed `<details>`.
5. THE Verification_Panel SHALL keep the scope text, "Applies to artifact …", `test_hash` and `fixture_hash` once each, both `code_sha256` values, and "Recorded run · …" WHEN replay is disabled.
6. WHILE no verification exists, THE Incident_Page SHALL contain no Verdict_Wording.

### Requirement 8: Playground

**User Story:** As a judge, I want a realistic checkout I can break, so that I see BlackBox record the failure.

#### Acceptance Criteria

1. THE Playground SHALL show a product page with a bundled original SVG product illustration, name, description, price and wallet balance, with pre-checkout values labeled "Scenario" or "Expected".
2. WHEN a trigger response arrives, THE Playground SHALL show a success state only for HTTP status below 500 with `order_count` above 0, and a failure state for HTTP status 500 or above.
3. WHEN the response is a failure with a lower `balance_after` and `order_count` 0, THE Playground SHALL state "Charged Rp X, no order created, HTTP N" with X computed from the response.
4. THE Playground SHALL keep the Scenario and Variant radios, the real `/api/demo/trigger` and `/api/demo/reset` calls, navigation to the recorded incident or trace, and SHALL contain no Verdict_Wording.

### Requirement 9: Regression gate and evidence

**User Story:** As a maintainer, I want the redesign proven against the existing suites, so that nothing regressed.

#### Acceptance Criteria

1. THE Dashboard SHALL pass `npx vitest run`, `npx tsc --noEmit`, `npx eslint .`, `npm run build` and the full Playwright suite against `docker compose up`.
2. THE screenshot spec SHALL write desktop (1440×900, full page) and mobile (375×812, full page) PNGs of overview, incidents, incident detail, investigation, verification, playground and playground result into `docs/screenshots/`, and SHALL assert no horizontal scroll on every mobile capture.
