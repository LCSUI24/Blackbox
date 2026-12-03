# Requirements Document

## Introduction

Final hackathon UI/UX pass on the existing dashboard (`apps/dashboard`). It restyles the existing pages with a Flight Recorder identity (graphite dark theme, recorder-orange `#FF7A1A`). It adds no backend feature, no Incident Explorer Phase 4, no mock data and no new dependency. Every figure shown comes from a real API or BFF response, or is a fixed scenario constant labeled as the scenario. BFF routes, key handling and text-only rendering are unchanged. Existing Playwright and Vitest selectors stay valid.

## Glossary

- **Dashboard**: The Next.js app in `apps/dashboard`.
- **App_Shell**: The layout with logo, sidebar navigation and project identity (`components/AppShell.tsx`).
- **Overview_Page**: `/`, fed by `GET /overview` (totals and 24 h counts; no time buckets).
- **Incident_Page**: `/incidents/{id}` with header, completeness banner, Trace_Explorer and Investigation_Panel.
- **Investigation_Panel**: `components/InvestigationPanel.tsx`, regions "Analysis", "Test", "Verify".
- **Playground**: `/demo` (`components/DemoPanel.tsx`), calling `/api/demo/trigger` and `/api/demo/reset`.
- **Scenario_Constants**: Starting balance Rp 500,000 (`db.create_demo_user`) and price Rp 150,000 (`demo.CHECKOUT_AMOUNT`).
- **Verdict_Wording**: Text matching `/verified/i` or `/(bug|issue|it|is|was|been|now) fixed/i`.

## Requirements

### Requirement 1: Identity and shell

**User Story:** As a developer, I want a recognizable, accessible shell, so that I always know where I am and which project I see.

#### Acceptance Criteria

1. THE App_Shell SHALL show an inline-SVG flight-recorder logo mark next to the "BlackBox" wordmark.
2. THE App_Shell SHALL mark the active navigation link with `aria-current="page"` and a visible brand indicator.
3. WHEN the overview API call succeeds, THE App_Shell SHALL show the project name and, when `is_demo` is true, a "Demo environment" badge.
4. IF the overview API call fails, THEN THE App_Shell SHALL omit the project identity without showing an error.
5. THE Dashboard SHALL give every focusable element a visible 2 px brand outline on `:focus-visible`, and every color token pair SHALL meet WCAG AA as checked by `lib/contrast.test.ts`.
6. WHILE the viewport is 375 px wide, THE Dashboard SHALL show every page without horizontal page scroll.

### Requirement 2: Overview

**User Story:** As a developer, I want a quick read of project health, so that I can decide where to look.

#### Acceptance Criteria

1. THE Overview_Page SHALL show the incident rate as `incidents_total / traces_total` in percent with one decimal, or "—" WHEN `traces_total` is 0.
2. THE Overview_Page SHALL show incidents by trigger as horizontal bars, sorted by count descending, each with its text label and count.
3. THE Overview_Page SHALL omit any activity-over-time chart, because the API returns no time-bucketed data.
4. WHEN a recent-incident row is clicked, THE Overview_Page SHALL open that incident.

### Requirement 3: Incident Explorer

**User Story:** As a developer, I want to scan incidents and rewind a trace, so that I can see what state changed.

#### Acceptance Criteria

1. THE Incident_List SHALL make each whole row (desktop) and card (mobile) one link with visible hover and focus states.
2. THE Incident_Page header SHALL show trigger, `METHOD route`, status, completeness, duration, opened time, invariant and trace id.
3. THE Trace_Explorer SHALL show per-type event icons, the step position "Step N of M", and the existing keyboard and URL step behavior.
4. THE State pane SHALL show each field as `pre → post` text with a change label, with changed fields visually emphasized.
5. WHILE a trace is incomplete, THE Incident_Page SHALL show the completeness banner above the explorer, stating that evidence may be missing.

### Requirement 4: Investigation and verification

**User Story:** As a developer, I want a guided path from incident to verified fix, so that the proof is easy to read and trust.

#### Acceptance Criteria

1. THE Investigation_Panel SHALL show a four-step progress list Analyze → Approve → Generate → Verify, derived from the current Investigation state, with "Step N of 4".
2. THE Investigation_Panel SHALL label the analysis source "AI" or "Rule-based fallback", and the suggested fix "Advisory, not applied".
3. WHEN a test artifact exists, THE Investigation_Panel SHALL show its pytest code with keyword, string, comment and number highlighting as React text spans, plus Copy and Download buttons.
4. WHEN a verification exists, THE Investigation_Panel SHALL show buggy and fixed runs side by side, each with its real output in a terminal-style panel.
5. WHEN the verdict is VERIFIED, THE Investigation_Panel SHALL show a prominent ok-toned verdict banner; WHEN the verdict is NOT_VERIFIED or INCONCLUSIVE, THE banner SHALL use the incident or warn tone and no success icon.
6. THE Investigation_Panel SHALL keep the scope text, "Applies to artifact …", `test_hash`, `fixture_hash`, both `code_sha256` values and "Recorded run · …" when replay is disabled.
7. WHILE no verification exists, THE Incident_Page SHALL contain no Verdict_Wording.

### Requirement 5: Playground

**User Story:** As a judge, I want a realistic checkout to break on purpose, so that I can see BlackBox record the failure.

#### Acceptance Criteria

1. THE Playground SHALL show a synthetic product card with price and starting balance from Scenario_Constants, labeled "Scenario", and the "Run checkout" button.
2. THE Playground SHALL place the Scenario and Variant choices in a separate "Developer controls" panel.
3. WHEN a trigger response arrives, THE Playground SHALL show HTTP status, balance before and after, orders created and the trace id from that response.
4. WHEN the response has status ≥ 500, a lower `balance_after` and `order_count` 0, THE Playground SHALL state the charged amount computed from the response and that no order was created.
5. THE Playground SHALL keep linking to the recorded trace or incident and SHALL contain no Verdict_Wording.
