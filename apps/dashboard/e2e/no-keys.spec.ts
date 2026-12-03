// CP-11: no project key reaches the browser (Req 9.1-9.3, 22.7). Runs against `docker compose up`.
// Keys come from E2E_INGEST_KEY / E2E_READ_KEY or the gitignored repo-root .env. They are never
// printed: every assertion is a boolean with a fixed message.
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type APIResponse, type Response } from "@playwright/test";

const KEY_RE = /bb[kr]_[A-Za-z0-9_-]{20,}/;
const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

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
const ingestKeys = [process.env.E2E_INGEST_KEY, env.BLACKBOX_BOOTSTRAP_PROJECT_KEY, env.SDK_PROJECT_KEY];
const readKeys = [process.env.E2E_READ_KEY, env.DASHBOARD_API_READ_KEY];
const clean = (ks: (string | undefined)[]) => ks.filter((k): k is string => !!k && k.length >= 8);
const KEYS = [...new Set([...clean(ingestKeys), ...clean(readKeys)])];

const leaks = (text: string) => KEY_RE.test(text) || KEYS.some((k) => text.includes(k));

test("no configured key or bb[kr]_ token appears in any response", async ({ page, request }) => {
  test.setTimeout(60_000);
  expect(clean(ingestKeys).length > 0, "an ingestion key is configured for the test").toBe(true);
  expect(clean(readKeys).length > 0, "a read key is configured for the test").toBe(true);

  const kinds = { html: 0, js: 0, css: 0, json: 0, rsc: 0 };
  let leaked = 0;
  const pending: Promise<void>[] = [];
  const inspect = async (r: Response | APIResponse) => {
    const type = (r.headers()["content-type"] ?? "").toLowerCase();
    if (type.includes("text/html")) kinds.html++;
    if (type.includes("javascript")) kinds.js++;
    if (type.includes("text/css")) kinds.css++;
    if (type.includes("application/json")) kinds.json++;
    if (type.includes("text/x-component")) kinds.rsc++;
    const headers = JSON.stringify(r.headers());
    const body = await r.body().then((b) => b.toString("utf8"), () => ""); // redirects have no body
    if (leaks(headers) || leaks(body)) leaked++;
  };
  // Only finished requests: body() of an aborted prefetch never settles. Aborted ones carry no body.
  page.on("requestfinished", (req) =>
    pending.push(req.response().then((r) => (r ? inspect(r) : undefined))),
  );

  // One demo trigger through the UI; the trigger response gives the trace and session user.
  await page.goto("/demo");
  await page.getByRole("radio", { name: /^Failure/ }).check();
  await page.getByRole("radio", { name: /^Buggy/ }).check();
  const triggered = page.waitForResponse((r) => r.url().endsWith("/api/demo/trigger"));
  await page.getByRole("button", { name: "Run checkout" }).click();
  const run = (await (await triggered).json()) as { trace_id: string; session_user_id: string };
  await page.waitForURL(new RegExp(`/incidents/${UUID}$`), { timeout: 20_000 });

  await page.goto(`/traces/${run.trace_id}`);
  await expect(page.getByRole("heading", { name: "Trace", exact: true })).toBeVisible();
  await page.goto("/");
  await page.goto("/incidents");
  // Client-side navigation to an incident detail fetches an RSC payload.
  await page.locator('a[href^="/incidents/"]').first().click();
  await page.waitForURL(new RegExp(`/incidents/${UUID}$`));
  await expect(page.getByRole("heading", { name: "Incident", exact: true })).toBeAttached();

  const poll = await request.get(`/api/traces/${run.trace_id}`);
  expect(poll.status() === 200, "trace poll returns 200").toBe(true);
  const bad = await request.get("/api/traces/not-a-uuid");
  expect(bad.status() === 422, "invalid trace id returns 422").toBe(true);
  const reset = await request.post("/api/demo/reset", {
    data: { session_user_id: run.session_user_id },
  });
  expect(reset.status() === 204, "demo reset returns 204").toBe(true);
  for (const r of [poll, bad, reset]) await inspect(r);

  await Promise.all(pending);
  for (const [kind, n] of Object.entries(kinds)) expect(n > 0, `captured ${kind} responses`).toBe(true);
  expect(leaked === 0, "no response contains a project key").toBe(true);
});
