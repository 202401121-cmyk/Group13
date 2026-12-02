/**
 * Screenshots of every screen for the design record (docs/design/ui/, docs/frontend-design.md). Not a check: it runs
 * only when SCREENS_DIR names the folder to write to, so the normal suite skips it.
 *   SCREENS_DIR=../docs/design/ui npx playwright test e2e/design --project=chromium
 */
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import {
  finishResearch,
  reachBrief,
  reachCriteria,
  reachQuestions,
  reachUnderstood,
  setTheme,
  signInTo,
  startScenario,
  waitForHydration,
} from "../quality/helpers";

const DIR = process.env["SCREENS_DIR"] ?? "";
const MISSING = "sess_000000000000000000000000";
const SIZES = [
  { name: "1440", width: 1440, height: 900 },
  { name: "390", width: 390, height: 844 },
] as const;

test.skip(!DIR, "Set SCREENS_DIR to take the design screenshots");

/** The page now, in light and then dark, back in light for the next step. */
async function shot(page: Page, name: string, size: string) {
  mkdirSync(DIR, { recursive: true });
  for (const theme of ["light", "dark"] as const) {
    await setTheme(page, theme);
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({
      path: join(DIR, `${name}-${size}-${theme}.jpg`),
      fullPage: true,
      type: "jpeg",
      quality: 80,
    });
  }
  await setTheme(page, "light");
}

for (const size of SIZES) {
  test.describe(`screens at ${size.name} px`, () => {
    test.use({ viewport: { width: size.width, height: size.height } });

    test("information pages", async ({ page }) => {
      for (const [name, path] of [
        ["home", "/"],
        ["about", "/about"],
        ["features", "/features"],
        ["faq", "/faq"],
        ["contact", "/contact"],
        ["privacy", "/privacy"],
        ["sign-in", "/sign-in"],
        ["not-found", "/no-such-page"],
        ["results-gone", `/s/${MISSING}/results`],
        // US-37's read-only page, from the mock's demo link.
        ["shared", "/shared/mockSharedResultsLink1"],
      ] as const) {
        await page.goto(path);
        await waitForHydration(page, "main");
        await shot(page, name, size.name);
      }
    });

    test("the search, from the request to the results", async ({ page }) => {
      await page.clock.install();
      await page.goto("/research");
      await waitForHydration(page, "#request-text");
      await shot(page, "request", size.name);
      await reachUnderstood(page);
      await shot(page, "understood", size.name);
      await reachCriteria(page);
      await shot(page, "criteria", size.name);
      await reachQuestions(page);
      await shot(page, "questions", size.name);
      const id = await reachBrief(page);
      await shot(page, "brief", size.name);
      await startScenario(page, id, "success");
      await page.clock.runFor(2_600);
      await shot(page, "research-progress", size.name);
      await finishResearch(page);
      await expect(page.getByRole("heading", { level: 1, name: /Results for your/ })).toBeVisible();
      await shot(page, "results", size.name);
      await page.getByRole("button", { name: "Change what matters" }).click();
      await shot(page, "results-rerank", size.name);
    });

    test("results states", async ({ page }) => {
      await page.clock.install();
      const id = await reachBrief(page);
      for (const scenario of ["disputed", "couldnt-check", "empty"] as const) {
        await startScenario(page, id, scenario);
        await finishResearch(page);
        await shot(page, `results-${scenario}`, size.name);
      }
    });

    test("signed in", async ({ page }) => {
      await signInTo(page, "/account");
      await shot(page, "account", size.name);
      await page.goto("/my-searches");
      await expect(page.getByRole("main").getByRole("listitem").first()).toBeVisible();
      await shot(page, "my-searches", size.name);
      // A saved search, with US-37's share panel under it.
      await page.getByRole("main").getByRole("listitem").first().getByRole("link").first().click();
      await expect(page.getByRole("heading", { name: "Share these results" })).toBeVisible();
      await shot(page, "saved-search", size.name);
    });
  });
}
