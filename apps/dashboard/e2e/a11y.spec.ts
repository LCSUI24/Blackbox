// Keyboard, reduced-motion and 375 px checks (Req 12.4, 12.10, 12.14, 15.3, 15.5, 15.6).
// Runs against `docker compose up` and reuses incidents already in the DB: it triggers no demo.
import { expect, test, type Page } from "@playwright/test";

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Path of the first incident listed on /incidents (opened by clicking it). */
async function openFirstIncident(page: Page): Promise<string> {
  await page.goto("/incidents");
  await page.locator('main a[href^="/incidents/"]:visible').first().click();
  await page.waitForURL(new RegExp(`/incidents/${UUID}$`));
  await expect(timeline(page).locator("ol > li > button").first()).toBeVisible();
  return new URL(page.url()).pathname;
}

const timeline = (page: Page) => page.getByRole("group", { name: "Timeline" });
const steps = (page: Page) => timeline(page).locator("ol > li > button");

/** Index of the step button with aria-current="step", or -1. */
const currentStep = (page: Page) =>
  steps(page).evaluateAll((bs) => bs.findIndex((b) => b.getAttribute("aria-current") === "step"));

const urlStep = (page: Page) => new URL(page.url()).searchParams.get("step");

test("Tab reaches every control on the incident page with a visible focus outline", async ({ page }) => {
  // A fresh load so sequential focus starts at the top, not after the clicked link.
  await page.goto(await openFirstIncident(page));
  await expect(steps(page).first()).toBeVisible();
  const expected = await page.evaluate((sel) => {
    const els = [...document.querySelectorAll<HTMLElement>(sel)].filter((e) => e.checkVisibility());
    els.forEach((e, i) => (e.dataset.a11yI = String(i)));
    return els.length;
  }, FOCUSABLE);
  expect(expected).toBeGreaterThan(0);

  const reached = new Set<string>();
  const noOutline: string[] = [];
  // Extra presses cover focusable scroll containers (e.g. the payload <pre>), which are also checked.
  for (let i = 0; i < expected + 10; i++) {
    await page.keyboard.press("Tab");
    const f = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      if (!el || el === document.body) return null;
      const cs = getComputedStyle(el);
      const visible = el.matches(":focus-visible") && cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0;
      const label = `${el.tagName.toLowerCase()} "${el.getAttribute("aria-label") ?? el.textContent?.trim().slice(0, 30) ?? ""}"`;
      return { id: el.dataset.a11yI ?? `unlisted ${label}`, label, visible };
    });
    if (f === null) continue;
    reached.add(f.id);
    if (!f.visible) noOutline.push(f.label);
  }
  expect(noOutline, "focused elements without a visible outline").toEqual([]);
  const missed = [...Array(expected).keys()].map(String).filter((i) => !reached.has(i));
  expect(missed, "controls Tab never reached").toEqual([]);
});

test("timeline keys change the step and the URL; reload restores it; ?step=abc selects the last", async ({ page }) => {
  const path = await openFirstIncident(page);
  const n = await steps(page).count();
  expect(n, "the incident has at least two events").toBeGreaterThanOrEqual(2);

  await steps(page).first().focus();
  const press = async (key: string, want: number) => {
    await page.keyboard.press(key);
    await expect.poll(() => currentStep(page)).toBe(want);
    expect(urlStep(page)).toBe(String(want));
  };
  await press("Home", 0);
  await press("ArrowRight", 1);
  await press("End", n - 1);
  await press("ArrowLeft", n - 2);

  await page.reload();
  await expect(steps(page).first()).toBeVisible();
  expect(await currentStep(page)).toBe(n - 2);

  await page.goto(`${path}?step=abc`);
  await expect(steps(page).first()).toBeVisible();
  expect(await currentStep(page)).toBe(n - 1);
});

test("reduced motion sets transition-duration to 0s", async ({ page }) => {
  await openFirstIncident(page);
  const duration = () => steps(page).first().evaluate((e) => getComputedStyle(e).transitionDuration);
  expect(await duration(), "the step button is transitioned without reduced motion").not.toBe("0s");
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await duration()).toBe("0s");
});

test("at 375 px the panes stack and no page scrolls horizontally", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  const noHorizontalScroll = async (where: string) => {
    const { sw, cw } = await page.evaluate(() => ({
      sw: document.documentElement.scrollWidth,
      cw: document.documentElement.clientWidth,
    }));
    expect(sw, `${where}: scrollWidth <= clientWidth`).toBeLessThanOrEqual(cw);
  };

  await page.goto("/");
  await noHorizontalScroll("/");
  await page.goto("/incidents");
  await noHorizontalScroll("/incidents");
  await openFirstIncident(page);
  await noHorizontalScroll("incident page");

  const panes = ['section[aria-label="Timeline"]', 'section[aria-label="Event"]', 'section[aria-label^="State"]'];
  const boxes = await Promise.all(panes.map((s) => page.locator(s).boundingBox()));
  const [a, b, c] = boxes.map((x) => {
    expect(x).not.toBeNull();
    return x!;
  });
  expect(b.y, "Event pane is below Timeline").toBeGreaterThanOrEqual(a.y + a.height);
  expect(c.y, "State pane is below Event").toBeGreaterThanOrEqual(b.y + b.height);
  expect(Math.abs(a.x - b.x) + Math.abs(b.x - c.x), "panes share one column").toBeLessThan(2);

  await page.goto("/demo");
  await noHorizontalScroll("/demo");
});
