// Captured strings render as text only (Req 12.5, 21.1, 21.2). Runs against `docker compose up`:
// events go straight to the Collector (no demo trigger). The ingestion key comes from
// E2E_INGEST_KEY or the gitignored repo-root .env and is never printed.
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

const COLLECTOR = process.env.E2E_COLLECTOR_URL ?? "http://localhost:8000";
const IMG = "<img src=x onerror=alert(1)>";
const SCRIPT = "<script>window.__xss=1</script>";
const LINK = '<a href="https://evil.example/a">click</a>';
const URL_VALUE = "https://evil.example/phish";

// Fixed ids: re-running re-posts the same events, which the Collector deduplicates.
const TRACE = "e5ca9e00-0000-4000-8000-000000000001";
const ev = (n: number) => `e5ca9e00-0000-4000-8000-00000000010${n}`;
const at = (n: number) => `2026-01-01T00:00:0${n}Z`;

function dotenv(): Record<string, string> {
  let text = "";
  try {
    text = readFileSync(path.resolve(process.cwd(), "../../.env"), "utf8");
  } catch {
    return {};
  }
  const out: Record<string, string> = {};
  for (const line of text.split(/\r?\n/)) {
    const m = /^\s*(?:export\s+)?([A-Z0-9_]+)\s*=\s*(.*)$/.exec(line);
    if (m) out[m[1]] = m[2].trim().replace(/^(['"])(.*)\1$/, "$2");
  }
  return out;
}

const env = dotenv();
const INGEST_KEY =
  process.env.E2E_INGEST_KEY ?? env.BLACKBOX_BOOTSTRAP_PROJECT_KEY ?? env.SDK_PROJECT_KEY ?? "";

const events = [
  {
    event_id: ev(1),
    trace_id: TRACE,
    sequence: 1,
    recorded_at: at(1),
    type: "request_start",
    operation: "http.request",
    safe_payload: { method: "POST", route: IMG },
  },
  {
    event_id: ev(2),
    trace_id: TRACE,
    sequence: 2,
    recorded_at: at(2),
    type: "domain_event",
    operation: IMG,
    safe_payload: { [IMG]: URL_VALUE, note: IMG, script: SCRIPT, link: LINK, url: URL_VALUE },
    parent_event_id: ev(1),
  },
  {
    event_id: ev(3),
    trace_id: TRACE,
    sequence: 3,
    recorded_at: at(3),
    type: "request_end",
    operation: "http.request",
    safe_payload: { method: "POST", route: IMG, status_code: 500, duration_ms: 12 },
    parent_event_id: ev(1),
  },
];

async function expectNothingInjected(page: Page) {
  await expect(page.locator('img[src="x"], [onerror]')).toHaveCount(0);
  await expect(page.locator('a[href*="evil.example"], script[src*="evil.example"]')).toHaveCount(0);
  expect(await page.evaluate(() => (window as unknown as { __xss?: unknown }).__xss)).toBeUndefined();
}

async function expectHostileStepShown(page: Page) {
  const timeline = page.getByRole("group", { name: "Timeline" });
  // Select step 0 (request_start), then step forward once to the hostile event.
  await timeline.locator("ol button").first().click();
  await timeline.getByRole("button", { name: "Next step" }).click();
  await expect(timeline.locator('[aria-current="step"]')).toContainText(IMG);

  const inspector = page.getByRole("region", { name: "Event" });
  await expect(inspector.getByText(IMG, { exact: true })).toBeVisible(); // operation row
  const payload = inspector.locator("pre");
  // The payload is shown as JSON, so each value appears in its JSON-encoded (quoted) form.
  for (const s of [IMG, SCRIPT, LINK, URL_VALUE]) await expect(payload).toContainText(JSON.stringify(s));
  await expectNothingInjected(page);
}

test("hostile operation, route and payload values render as plain text", async ({ page, request }) => {
  expect(INGEST_KEY.length >= 8, "an ingestion key is configured for the test").toBe(true);
  let dialogs = 0;
  page.on("dialog", (d) => {
    dialogs++;
    void d.dismiss();
  });

  const res = await request.post(`${COLLECTOR}/api/v1/events/batch`, {
    headers: { Authorization: `Bearer ${INGEST_KEY}` },
    data: { events },
  });
  expect(res.status(), "collector accepts the batch").toBe(202);

  await page.goto(`/traces/${TRACE}`);
  await expect(page.getByRole("heading", { name: "Trace", exact: true })).toBeVisible();
  await expect(page.locator("header").getByText(`POST ${IMG}`)).toBeVisible(); // route as text
  await expectHostileStepShown(page);

  await page.getByRole("link", { name: /View incident/ }).click();
  await page.waitForURL(/\/incidents\/[0-9a-f-]{36}$/);
  await expect(page.locator("header").getByText("HTTP 5xx", { exact: true })).toBeVisible();
  await expect(page.locator("header").getByText(`POST ${IMG}`)).toBeVisible();
  await expectHostileStepShown(page);

  expect(dialogs, "no dialog fired").toBe(0);
});
