// Double-charge journey through the real UI, BFF, API and replay-sandbox (business-invariant-engine 8.1).
// Runs against `docker compose up` with no LLM key set, so analysis is the rule-based fallback.
import { expect, test, type Page, type Response } from "@playwright/test";

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const KEY_RE = /bb[kr]_[A-Za-z0-9_-]{20,}/;

async function runDoubleCharge(page: Page, variant: "Buggy" | "Fixed") {
  await page.goto("/demo");
  await page.getByRole("radio", { name: /^Double charge/ }).check();
  await page.getByRole("radio", { name: new RegExp(`^${variant}`) }).check();
  await page.getByRole("button", { name: "Run checkout" }).click();
}

test("double charge: buggy → invariant incident → VERIFIED; fixed → passing trace", async ({ page }) => {
  test.setTimeout(240_000); // verify alone may take up to ~90 s

  let leaked = 0;
  const pending: Promise<void>[] = [];
  const inspect = async (r: Response) => {
    const body = await r.body().then((b) => b.toString("utf8"), () => ""); // redirects have no body
    if (KEY_RE.test(JSON.stringify(r.headers())) || KEY_RE.test(body)) leaked++;
  };
  // Only finished requests: body() of an aborted prefetch never settles.
  page.on("requestfinished", (req) => pending.push(req.response().then((r) => (r ? inspect(r) : undefined))));

  await runDoubleCharge(page, "Buggy");
  await page.waitForURL(new RegExp(`/incidents/${UUID}$`), { timeout: 20_000 });
  await expect(page.getByText("HTTP 200 · Business invariant violated")).toBeVisible();
  const state = page.getByRole("region", { name: /^State/ });
  await expect(state.getByText("Violated", { exact: true })).toBeVisible();
  await expect(state.getByText("checkout_debits_once", { exact: true })).toBeVisible();
  await expect(state.getByText("350,000", { exact: true })).toBeVisible(); // expected
  await expect(state.getByText("200,000", { exact: true })).toBeVisible(); // actual

  const analysis = page.getByRole("region", { name: "Analysis" });
  await analysis.getByRole("button", { name: "Analyze incident" }).click();
  await expect(analysis.getByText("Rule-based fallback", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(analysis.getByText(/checkout_debits_once/).first()).toBeVisible();

  const testSection = page.getByRole("region", { name: "Test", exact: true });
  await testSection.getByRole("checkbox", { name: "I approve this invariant" }).check();
  await testSection.getByRole("button", { name: "Generate test" }).click();
  await expect(testSection.locator("pre")).toContainText("def test_checkout_debits_once", { timeout: 20_000 });

  const verify = page.getByRole("region", { name: "Verify" });
  await verify.getByRole("button", { name: "Reproduce & verify" }).click();
  await expect(verify.getByText("Verified", { exact: true })).toBeVisible({ timeout: 100_000 });
  await expect(verify.getByRole("region", { name: "Buggy run" }).getByText("Failed as expected", { exact: true })).toBeVisible();
  await expect(verify.getByRole("region", { name: "Fixed run" }).getByText("Passed", { exact: true })).toBeVisible();

  await runDoubleCharge(page, "Fixed");
  await page.waitForURL(new RegExp(`/traces/${UUID}$`), { timeout: 20_000 });
  await expect(page.getByText("Complete", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: /^State/ }).getByText("Passed", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: /View incident/ })).toHaveCount(0);

  await Promise.all(pending);
  expect(leaked === 0, "no response contains a bbk_/bbr_ token").toBe(true);
});
