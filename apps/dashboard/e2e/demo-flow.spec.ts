// Demo flow through the real UI, BFF, checkout-demo, SDK, collector and DB (Req 16.8–16.10,
// 19.6, 19.12, 22.6). No mocks or route interception: run against `docker compose up`.
import { expect, test, type Page } from "@playwright/test";

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
// "Fixed" alone is the variant name; verdict wording is "verified" or "<something> fixed".
const VERDICT = [/verified/i, /\b(bug|issue|it|is|was|been|now)\s+fixed\b/i];

async function expectNoVerdict(page: Page) {
  const text = await page.locator("body").innerText();
  for (const re of VERDICT) expect(text, `verdict wording ${re}`).not.toMatch(re);
}

async function runCheckout(page: Page, scenario: "Failure" | "Success", variant: "Buggy" | "Fixed") {
  await page.goto("/demo");
  await expect(page.getByRole("heading", { name: "Checkout demo" })).toBeVisible();
  await expectNoVerdict(page);
  await page.getByRole("radio", { name: new RegExp(`^${scenario}`) }).check();
  await page.getByRole("radio", { name: new RegExp(`^${variant}`) }).check();
  await page.getByRole("button", { name: "Run checkout" }).click();
}

async function expectIncident(page: Page, balance: string) {
  await page.waitForURL(new RegExp(`/incidents/${UUID}$`), { timeout: 20_000 });
  const header = page.locator("header").filter({ has: page.getByText("HTTP 5xx", { exact: true }) });
  await expect(header).toBeVisible();
  await expect(header.getByText("500", { exact: true })).toBeVisible();
  await expect(header.getByText("Complete", { exact: true })).toBeVisible();
  // Default step is the last one, so the state pane shows the checkout snapshot.
  const state = page.getByRole("region", { name: /^State/ });
  await expect(state.getByRole("row", { name: /^balance/ })).toContainText(balance);
  await expect(state.getByRole("row", { name: /^order_count/ })).toContainText("0 → 0");
  await expectNoVerdict(page);
}

test("failure/buggy opens an HTTP 5xx incident with balance 500,000 → 350,000", async ({ page }) => {
  await runCheckout(page, "Failure", "Buggy");
  await expectIncident(page, "500000 → 350000");
});

test("failure/fixed opens an incident with balance 500,000 → 500,000", async ({ page }) => {
  await runCheckout(page, "Failure", "Fixed");
  await expectIncident(page, "500000 → 500000");
});

test("success opens the trace page with no incident link", async ({ page }) => {
  await runCheckout(page, "Success", "Buggy");
  await page.waitForURL(new RegExp(`/traces/${UUID}$`), { timeout: 20_000 });
  await expect(page.getByRole("heading", { name: "Trace", exact: true })).toBeVisible();
  await expect(page.getByText("Complete", { exact: true })).toBeVisible();
  const state = page.getByRole("region", { name: /^State/ });
  await expect(state.getByRole("row", { name: /^balance/ })).toContainText("500000 → 350000");
  await expect(state.getByRole("row", { name: /^order_count/ })).toContainText("0 → 1");
  await expect(page.getByRole("link", { name: /View incident/ })).toHaveCount(0);
  await expectNoVerdict(page);
});
