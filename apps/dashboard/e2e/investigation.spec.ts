// Investigation journey through the real UI, BFF, API and replay-sandbox (Req 7.4, 6.6).
// Runs against `docker compose up` with no LLM key set, so analysis is the rule-based fallback.
import { expect, test, type Response } from "@playwright/test";

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const KEY_RE = /bb[kr]_[A-Za-z0-9_-]{20,}/;
const HEX64 = /^[0-9a-f]{64}$/;

test("buggy failure → analyze → approve → generate → verify shows VERIFIED", async ({ page }) => {
  test.setTimeout(180_000); // verify alone may take up to ~90 s

  let leaked = 0;
  const pending: Promise<void>[] = [];
  const inspect = async (r: Response) => {
    const body = await r.body().then((b) => b.toString("utf8"), () => ""); // redirects have no body
    if (KEY_RE.test(JSON.stringify(r.headers())) || KEY_RE.test(body)) leaked++;
  };
  // Only finished requests: body() of an aborted prefetch never settles.
  page.on("requestfinished", (req) => pending.push(req.response().then((r) => (r ? inspect(r) : undefined))));

  await page.goto("/demo");
  await page.getByRole("radio", { name: /^Failure/ }).check();
  await page.getByRole("radio", { name: /^Buggy/ }).check();
  await page.getByRole("button", { name: "Run checkout" }).click();
  await page.waitForURL(new RegExp(`/incidents/${UUID}$`), { timeout: 20_000 });

  const analysis = page.getByRole("region", { name: "Analysis" });
  await analysis.getByRole("button", { name: "Analyze incident" }).click();
  await expect(analysis.getByText("Rule-based fallback", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(analysis.getByText("Hypothesis (evidence-based, not a confirmed diagnosis)")).toBeVisible();
  await expect(analysis.getByText(/non-atomic debit/i)).toBeVisible();

  const testSection = page.getByRole("region", { name: "Test", exact: true });
  const generate = testSection.getByRole("button", { name: "Generate test" });
  await expect(generate).toBeDisabled();
  await testSection.getByRole("checkbox", { name: "I approve this invariant" }).check();
  await generate.click();
  const code = testSection.locator("pre");
  await expect(code).toContainText("def test_failed_checkout_keeps_balance", { timeout: 20_000 });
  const testHash = (await testSection.locator("dd", { hasText: /^[0-9a-f]{64}$/ }).allInnerTexts()).map((s) => s.trim());
  expect(testHash.length, "test_hash and fixture_hash shown").toBe(2);
  for (const h of testHash) expect(h).toMatch(HEX64);

  const verify = page.getByRole("region", { name: "Verify" });
  await verify.getByRole("button", { name: "Reproduce & verify" }).click();
  await expect(verify.getByText("Verified", { exact: true })).toBeVisible({ timeout: 100_000 });
  await expect(verify.getByText("applies only to this test, fixture and bundled code versions")).toBeVisible();
  await expect(verify.getByRole("region", { name: "Buggy run" }).getByText("Failed as expected", { exact: true })).toBeVisible();
  await expect(verify.getByRole("region", { name: "Fixed run" }).getByText("Passed", { exact: true })).toBeVisible();
  // The verdict applies to the same hashes the generated test shows.
  for (const h of testHash) await expect(verify.getByText(h, { exact: true })).toBeVisible();

  await Promise.all(pending);
  expect(leaked === 0, "no response contains a bbk_/bbr_ token").toBe(true);
});
