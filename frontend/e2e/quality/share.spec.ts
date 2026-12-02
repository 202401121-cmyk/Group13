/**
 * US-37 in mock mode: a saved result exports to PDF and CSV, and its owner shares it with a read-only link that opens
 * the same results in a tab with nobody signed in. Turning the link off makes it say it doesn't work. The shared page
 * and the panel pass axe at 390 and 1440 px, light and dark. The printout keeps the results and the evidence list, and
 * leaves out the site around them.
 *
 * The mock keeps its links in this browser's localStorage, so a second tab in the same context opens them, signed out
 * (sign-in lives in each tab's sessionStorage). MOCK_SHARED_TOKEN always opens the first saved search.
 */
import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";
import { checkRow, signInTo } from "./helpers";

const DEMO = "/shared/mockSharedResultsLink1";
const GONE = "This link doesn't work";
const SIZES = [
  { width: 390, height: 844 },
  { width: 1440, height: 900 },
];

async function openFirstSaved(page: Page) {
  await signInTo(page, "/my-searches");
  await page.getByRole("main").getByRole("listitem").first().getByRole("link").click();
  await expect(page.getByRole("heading", { level: 1, name: /Results for your/ })).toBeVisible();
}

test.describe("share a saved result", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("make a link, open it signed out, turn it off", async ({ page, context }) => {
    await openFirstSaved(page);
    const panel = page.getByRole("region", { name: "Share these results" });
    await panel.getByRole("button", { name: "Make a share link" }).click();
    const address = panel.getByRole("textbox", { name: /Your share link/ });
    await expect(address).toBeVisible();
    const url = await address.inputValue();
    expect(url).toMatch(/\/shared\/[A-Za-z0-9_-]{22}$/);

    // Another tab: nobody is signed in there.
    const viewer = await context.newPage();
    await viewer.goto(url);
    await expect(
      viewer.getByRole("heading", { level: 1, name: "Shared laptop results" }),
    ).toBeVisible();
    await expect(viewer.getByText(/Someone shared these results with you/)).toBeVisible();
    await expect(
      viewer.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Sign in" }),
    ).toBeVisible();
    await expect(viewer.getByRole("heading", { level: 2, name: "Best match" })).toBeVisible();
    // Read-only: nothing to change, nothing to share, and nothing of what was asked.
    await expect(viewer.getByRole("button", { name: /Change what matters/ })).toHaveCount(0);
    await expect(viewer.getByRole("region", { name: "Share these results" })).toHaveCount(0);
    await expect(viewer.getByText(/You asked:/)).toHaveCount(0);

    await panel.getByRole("button", { name: "Turn off this link" }).click();
    await expect(panel.getByRole("status")).toHaveText(/Sharing is off/);
    await viewer.reload();
    await expect(viewer.getByRole("heading", { level: 1, name: GONE })).toBeVisible();
    await viewer.close();
  });

  test("a made-up link says it doesn't work", async ({ page }) => {
    await page.goto("/shared/AAAAAAAAAAAAAAAAAAAAAA");
    await expect(page.getByRole("heading", { level: 1, name: GONE })).toBeVisible();
    await expect(page.getByRole("link", { name: "Start a search" })).toBeVisible();
  });

  test("Save as PDF opens the print dialog, and the printout keeps the results and their evidence", async ({
    page,
  }) => {
    await page.addInitScript(() => {
      (window as unknown as { printed: number }).printed = 0;
      window.print = () => {
        (window as unknown as { printed: number }).printed++;
      };
    });
    await page.goto(DEMO);
    await expect(page.getByRole("heading", { level: 1, name: /Shared .*results/ })).toBeVisible();
    await page.getByRole("button", { name: "Save as PDF" }).click();
    expect(await page.evaluate(() => (window as unknown as { printed: number }).printed)).toBe(1);

    const evidence = page.locator("[data-print-evidence]");
    await expect(evidence).toBeHidden(); // on screen the cards and the drawer show it
    await page.emulateMedia({ media: "print" });
    await expect(evidence).toBeVisible();
    await expect(page.getByText(/^Sample note: one video site/)).toBeVisible(); // the coverage note is printed
    await expect(evidence).toContainText("Evidence and sources");
    await expect(evidence).toContainText(/Score \d/);
    await expect(evidence).toContainText("Confidence:");
    await expect(evidence.locator("[data-print-claim]").first()).toContainText("https://");
    await expect(page.getByRole("heading", { level: 2, name: "Best match" })).toBeVisible();
    await expect(page.locator("header").first()).toBeHidden();
    await expect(page.locator("footer").first()).toBeHidden();
    await expect(page.getByRole("button", { name: "Save as PDF" })).toBeHidden();
    const colours = await page.evaluate(() => {
      const card = document.querySelector("h1")!;
      return [getComputedStyle(document.body).backgroundColor, getComputedStyle(card).color];
    });
    expect(colours).toEqual(["rgb(255, 255, 255)", "rgb(0, 0, 0)"]);
    await page.emulateMedia({ media: "screen" });
  });

  test("Download CSV saves one row per product per criterion, safe to open", async ({ page }) => {
    await openFirstSaved(page);
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download CSV" }).click(),
    ]);
    expect(download.suggestedFilename()).toMatch(
      /^shopsense-laptop-results-\d{4}-\d{2}-\d{2}\.csv$/,
    );
    const text = (await readFile((await download.path())!, "utf8")).replace(
      new RegExp(`^${String.fromCharCode(0xfeff)}`),
      "",
    );
    const rows = text.trimEnd().split("\r\n");
    expect(rows[0]).toBe(
      '"Rank","Product","Score","Confidence","Criterion","Value","Unit","Verified or estimated","Source address","May be promotional"',
    );
    expect(rows.length).toBeGreaterThan(3);
    // Formula-like cells are covered by the unit tests (src/lib/results/csv.test.ts), with data that has them.
    await expect(
      page.getByRole("status").filter({ hasText: "Your CSV file is downloading." }),
    ).toBeVisible();
  });
});

test.describe("axe, at 390 and 1440 px, light and dark", () => {
  test("the shared page, a gone link, and the share panel with a link made", async ({ page }) => {
    for (const size of SIZES) {
      await page.setViewportSize(size);
      await page.goto(DEMO);
      await expect(page.getByRole("heading", { level: 1, name: /Shared .*results/ })).toBeVisible();
      await checkRow(page, `shared page (${size.width} px)`);
      await page.goto("/shared/AAAAAAAAAAAAAAAAAAAAAA");
      await expect(page.getByRole("heading", { level: 1, name: GONE })).toBeVisible();
      await checkRow(page, `shared link gone (${size.width} px)`);
    }
    await openFirstSaved(page);
    for (const size of SIZES) {
      await page.setViewportSize(size);
      const panel = page.getByRole("region", { name: "Share these results" });
      if ((await panel.getByRole("textbox").count()) === 0)
        await panel.getByRole("button", { name: "Make a share link" }).click();
      await expect(panel.getByRole("textbox", { name: /Your share link/ })).toBeVisible();
      await checkRow(page, `share panel, link made (${size.width} px)`);
    }
  });
});
