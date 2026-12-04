// Documentation screenshots (visual-redesign task 10). Skipped unless SCREENSHOTS=1; needs `docker compose up`.
// One real failure/buggy checkout feeds every capture; nothing is mocked.
import { expect, test, type Page, type Route } from "@playwright/test";

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const OUT = "../../docs/screenshots";
const DESKTOP = { width: 1440, height: 900 };
const MOBILE = { width: 375, height: 812 };

test.skip(process.env.SCREENSHOTS !== "1", "set SCREENSHOTS=1 to capture documentation screenshots");

// animations: "disabled" finishes CSS transitions; reduced motion (set below) turns off Recharts' JS draw-in.
// Scroll to the top first: sticky bars are drawn at the current scroll offset in a full-page capture.
async function shot(page: Page, name: string) {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true, animations: "disabled" });
}

async function noHorizontalScroll(page: Page) {
  const { sw, cw } = await page.evaluate(() => ({
    sw: document.documentElement.scrollWidth,
    cw: document.documentElement.clientWidth,
  }));
  expect(sw, "no horizontal scroll at 375 px").toBeLessThanOrEqual(cw);
}

/** Desktop capture, then the same page state at 375 px (unless desktopOnly), then back to desktop. */
async function both(page: Page, name: string, ready: () => Promise<void>, desktopOnly = false) {
  await ready();
  await shot(page, name);
  if (desktopOnly) return;
  await page.setViewportSize(MOBILE);
  await ready();
  await noHorizontalScroll(page);
  await shot(page, `${name}-mobile`);
  await page.setViewportSize(DESKTOP);
}

/** Every lazy chart has replaced its skeleton and at least one Recharts SVG is drawn. */
async function chartsReady(page: Page) {
  await expect(page.locator("main .recharts-surface").first()).toBeVisible({ timeout: 20_000 });
  await expect(page.locator("main .skeleton")).toHaveCount(0);
}

test("capture documentation screenshots", async ({ page }) => {
  test.setTimeout(300_000); // verify alone may take up to ~90 s
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize(DESKTOP);

  const runButton = page.getByRole("button", { name: "Run checkout" });
  await page.goto("/demo");
  await both(page, "playground", () => expect(runButton).toBeVisible());

  // Hold the first trace poll so the playground result is on screen before it navigates away.
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  let first = true;
  await page.route("**/api/traces/**", async (route: Route) => {
    if (first) {
      first = false;
      await held;
    }
    await route.continue();
  });
  await page.getByRole("radio", { name: /^Failure/ }).check();
  await page.getByRole("radio", { name: /^Buggy/ }).check();
  await runButton.click();
  await both(page, "playground-result", () => expect(page.getByText(/^Charged /)).toBeVisible({ timeout: 20_000 }));
  release();

  await page.waitForURL(new RegExp(`/incidents/${UUID}$`), { timeout: 20_000 });
  const incident = new URL(page.url()).pathname;
  // The default (last) step's snapshot is the debit-without-order one.
  await both(page, "incident-detail", () => expect(page.getByText("State corruption", { exact: true })).toBeVisible());

  const analysis = page.getByRole("region", { name: "Analysis" });
  await analysis.getByRole("button", { name: "Analyze incident" }).click();
  await expect(analysis.getByText("Rule-based fallback", { exact: true })).toBeVisible({ timeout: 30_000 });
  const testSection = page.getByRole("region", { name: "Test", exact: true });
  await testSection.getByRole("checkbox", { name: "I approve this invariant" }).check();
  await testSection.getByRole("button", { name: "Generate test" }).click();
  await both(page, "investigation", () =>
    expect(testSection.locator("pre")).toContainText("def test_failed_checkout_keeps_balance", { timeout: 20_000 }),
  );

  const verify = page.getByRole("region", { name: "Verify" });
  await verify.getByRole("button", { name: "Reproduce & verify" }).click();
  await both(page, "verification", () => expect(verify.getByText("Verified", { exact: true })).toBeVisible({ timeout: 100_000 }));

  await page.goto("/");
  await both(page, "overview", () => chartsReady(page));
  await page.goto("/?range=7d");
  await both(page, "overview-7d", () => chartsReady(page), true);

  await page.goto("/incidents");
  await both(page, "incidents", () => expect(page.locator(`main a[href="${incident}"]:visible`).first()).toBeVisible());

  // Double charge (business-invariant-engine 8.1): desktop only, same held-poll trick.
  await page.goto("/demo");
  let releaseDc!: () => void;
  const heldDc = new Promise<void>((r) => (releaseDc = r));
  let firstDc = true;
  await page.unroute("**/api/traces/**");
  await page.route("**/api/traces/**", async (route: Route) => {
    if (firstDc) {
      firstDc = false;
      await heldDc;
    }
    await route.continue();
  });
  await page.getByRole("radio", { name: /^Double charge/ }).check();
  await page.getByRole("radio", { name: /^Buggy/ }).check();
  await runButton.click();
  await both(page, "double-charge-result", () => expect(page.getByText(/more than the price$/)).toBeVisible({ timeout: 20_000 }), true);
  releaseDc();

  await page.waitForURL(new RegExp(`/incidents/${UUID}$`), { timeout: 20_000 });
  await both(page, "double-charge-incident", () => expect(page.getByText("200,000", { exact: true })).toBeVisible(), true);
  await analysis.getByRole("button", { name: "Analyze incident" }).click();
  await expect(analysis.getByText("Rule-based fallback", { exact: true })).toBeVisible({ timeout: 30_000 });
  await testSection.getByRole("checkbox", { name: "I approve this invariant" }).check();
  await testSection.getByRole("button", { name: "Generate test" }).click();
  await expect(testSection.locator("pre")).toContainText("def test_checkout_debits_once", { timeout: 20_000 });
  await verify.getByRole("button", { name: "Reproduce & verify" }).click();
  await both(page, "double-charge-verification", () => expect(verify.getByText("Verified", { exact: true })).toBeVisible({ timeout: 100_000 }), true);
});
