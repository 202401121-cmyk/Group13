/**
 * US-50's final check (S6-15): four short journeys a shopper takes, in a real browser, against the real backend on its
 * fake stack (backend/tests/worst_case/fake_stack.py, started with --accounts): fake LLM providers, the search's stub
 * stages, a database kept in the backend's memory, and sign-in checked against a local test key. axe (WCAG 2.2 AA, the
 * quality gate's tags, light and dark) runs on every page they visit. Made-up requests and made-up shoppers only.
 *
 * a. A guest goes from a typed request to results, with one answer typed and one given with a button. The results
 *    show both tiers (ranked, and "Not checked yet"); moving a slider in "Change what matters" changes the order or the
 *    shares; and "Where this comes from" labels a comment that may be promotional, with its reason (US-36).
 * b. A signed-in shopper's saved search downloads as CSV, with the "May be promotional" column, and shares through a
 *    link that opens signed out in a fresh browser, then stops working once it is turned off.
 * c. A signed-in shopper's answers are remembered and fill in on a second search of the same kind; one remembered item
 *    is then deleted from the account page.
 * d. The database goes down (docs/drills.md section 3): health says so, saved searches say they can't be reached right
 *    now, and searching still works, its result marked as not saved.
 *
 * Signing in: the fake stack's POST /fake/session makes a made-up shopper and their session, which goes into the page's
 * storage where supabase-js keeps one after a Google sign-in (the frontend is built with the fake stack as its Supabase
 * address). The backend checks the token as it would a real one. Google's own pages are not part of this test.
 *
 * Run by e2e/merge/playwright.merge.config.ts, which starts both servers. It skips itself without MERGE_E2E=1.
 */
import { readFile } from "node:fs/promises";
import {
  expect,
  request as api,
  test,
  type APIRequestContext,
  type BrowserContext,
  type Page,
} from "@playwright/test";
import { checkRow } from "../quality/helpers";
import { REQUEST, startResearch } from "./flow";

const BACKEND = "http://localhost:8100";
/** Where supabase-js keeps the session: sb-<first part of the project's host>-auth-token. */
const SESSION_KEY = "sb-localhost-auth-token";
const PROMOTIONAL = "May be promotional";
const LINK_GONE = "This link doesn't work";
const SAVED_UNAVAILABLE =
  "Your saved searches can't be reached right now. Searching still works; please try again in a minute.";
const NOT_SAVED =
  "This result isn't saved. It stays at this address for up to 30 minutes, then it's gone.";

test.skip(
  process.env["MERGE_E2E"] !== "1",
  "merge: run with e2e/merge/playwright.merge.config.ts and MERGE_E2E=1",
);

test.describe.configure({ timeout: 240_000 });

// The database comes back after every journey, from a fresh request context, whatever happened to the test's own.
test.afterEach(async () => {
  const backend = await api.newContext({ baseURL: BACKEND });
  try {
    expect((await backend.put("/fake/database", { data: { down: false } })).ok()).toBe(true);
  } finally {
    await backend.dispose();
  }
});

/** A made-up shopper, signed in for every page this context opens. */
async function signIn(context: BrowserContext, request: APIRequestContext) {
  const answer = await request.post(`${BACKEND}/fake/session`);
  expect(answer.ok()).toBe(true);
  const session = JSON.stringify(await answer.json());
  await context.addInitScript(
    ([key, value]) => window.localStorage.setItem(key!, value!),
    [SESSION_KEY, session],
  );
}

async function database(request: APIRequestContext, down: boolean) {
  const answer = await request.put(`${BACKEND}/fake/database`, { data: { down } });
  expect(answer.ok()).toBe(true);
}

/** The results page with the search finished: its best match is there. */
async function finishedResults(page: Page) {
  await expect(page.getByRole("heading", { name: "Best match" })).toBeVisible({ timeout: 60_000 });
}

/** Each card's text, top to bottom: its name and rank, then its score or share as shown. */
function cards(page: Page): Promise<string[]> {
  return page
    .locator("article")
    .evaluateAll((els) => els.map((e) => (e.textContent ?? "").replace(/\s+/g, " ").slice(0, 400)));
}

test("a: a guest goes from a typed request to results, re-weighs them and sees a comment that may be promotional", async ({
  page,
}) => {
  const answers = await startResearch(page, {
    typed: "It matters a lot to me",
    visit: (name) => checkRow(page, `a, ${name}`),
  });
  expect(answers).toBeGreaterThanOrEqual(2); // one typed, at least one with a button
  await finishedResults(page);

  // Both tiers: the ranked products, then "Not checked yet" with the one we couldn't check.
  const notChecked = page.getByRole("list", { name: "Not checked yet" });
  await expect(page.getByRole("heading", { level: 2, name: "Not checked yet" })).toBeVisible();
  await expect(notChecked.getByRole("article")).toHaveCount(1);
  expect(await page.locator("article").count()).toBeGreaterThan(1);
  await checkRow(page, "a, results");

  // "Where this comes from" on the best match's first reason: a Reddit comment that may be promotional, and why.
  const best = page.getByRole("article").first();
  await best
    .getByRole("list", { name: /^Main reasons for / })
    .getByRole("button", { name: /^Where this comes from: / })
    .first()
    .click();
  const drawer = page.getByRole("dialog", { name: /: where this comes from$/ });
  await expect(drawer).toBeVisible();
  const flagged = drawer.getByRole("listitem").filter({ hasText: PROMOTIONAL });
  await expect(flagged).toHaveCount(1);
  await expect(flagged).toContainText("reads like an advert");
  await expect(flagged).toContainText("Reddit");
  await checkRow(page, "a, where this comes from");
  await drawer.getByRole("button", { name: "Close" }).click();
  await expect(drawer).toBeHidden();

  // "Change what matters": everything on the last criterion changes the order or the shares, in the browser.
  const before = await cards(page);
  await page.getByRole("button", { name: "Change what matters" }).click();
  const sliders = page.getByLabel(/, slide from 0 to 10$/);
  await expect(sliders.first()).toBeVisible();
  const n = await sliders.count();
  expect(n).toBeGreaterThan(1);
  await sliders.first().focus();
  await page.keyboard.press("Home");
  await sliders.nth(n - 1).focus();
  await page.keyboard.press("End");
  await expect(
    page.getByText("Confidence was worked out for your original priorities."),
  ).toBeVisible();
  await expect.poll(() => cards(page)).not.toEqual(before);
  await checkRow(page, "a, change what matters");
});

test("b: a saved search downloads as CSV and shares a link that works signed out until it is turned off", async ({
  page,
  context,
  browser,
  request,
}) => {
  await signIn(context, request);
  await startResearch(page);
  await finishedResults(page);

  await page.goto("/my-searches");
  await expect(page.getByRole("heading", { level: 1, name: "My searches" })).toBeVisible();
  const saved = page.getByRole("main").getByRole("listitem").filter({ hasText: REQUEST });
  await expect(saved).toHaveCount(1);
  await checkRow(page, "b, my searches");
  await saved.getByRole("link").first().click();
  await expect(page.getByRole("heading", { level: 1, name: /Results for your/ })).toBeVisible();
  await finishedResults(page);
  await checkRow(page, "b, a saved search");

  // CSV: one row per product per criterion, with the promotional column, and the flagged comment's reason in it.
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download CSV" }).click(),
  ]);
  const csv = (await readFile((await download.path())!, "utf8")).replace(
    new RegExp(`^${String.fromCharCode(0xfeff)}`),
    "",
  );
  const rows = csv.trimEnd().split("\r\n");
  expect(rows[0]).toContain(`"${PROMOTIONAL}"`);
  expect(rows.length).toBeGreaterThan(3);
  expect(rows.some((row) => row.includes('"Yes: reads like an advert"'))).toBe(true);

  // Share: a link, opened in a fresh browser where nobody is signed in.
  const panel = page.getByRole("region", { name: "Share these results" });
  await panel.getByRole("button", { name: "Make a share link" }).click();
  const address = panel.getByRole("textbox", { name: /Your share link/ });
  await expect(address).toBeVisible();
  const url = await address.inputValue();
  expect(url).toMatch(/\/shared\/[A-Za-z0-9_-]{22}$/);
  await checkRow(page, "b, share panel with a link");

  const stranger = await browser.newContext();
  try {
    const viewer = await stranger.newPage();
    await viewer.goto(url);
    await expect(viewer.getByRole("heading", { level: 1, name: /Shared .*results/ })).toBeVisible();
    await expect(viewer.getByRole("heading", { level: 2, name: "Best match" })).toBeVisible();
    await expect(
      viewer.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Sign in" }),
    ).toBeVisible();
    await expect(viewer.getByRole("button", { name: /Change what matters/ })).toHaveCount(0);
    await checkRow(viewer, "b, shared page, signed out");

    await panel.getByRole("button", { name: "Turn off this link" }).click();
    await expect(panel.getByRole("status")).toHaveText(/Sharing is off/);
    await viewer.reload();
    await expect(viewer.getByRole("heading", { level: 1, name: LINK_GONE })).toBeVisible();
    await checkRow(viewer, "b, shared link turned off");
  } finally {
    await stranger.close();
  }
});

test("c: a signed-in shopper's answers fill in on the next search of the same kind, and one is deleted", async ({
  page,
  context,
  request,
}) => {
  await signIn(context, request);
  await startResearch(page);
  await finishedResults(page);

  // The same kind of search again: what was answered last time is already filled in, marked as remembered.
  await page.goto("/");
  await page.getByLabel("Describe what you're looking for").fill(REQUEST);
  await page.getByRole("button", { name: /Start my research/ }).click();
  await page.getByRole("button", { name: /Looks right/ }).click();
  await expect(page.getByRole("button", { name: /Start the questions/ })).toBeEnabled({
    timeout: 30_000,
  });
  await page.getByRole("button", { name: /Start the questions/ }).click();
  await expect(page).toHaveURL(/\/questions$/);
  // A question's own row (not "Also remembered from your earlier searches"), settled from memory and not asked again.
  const remembered = page.locator("#answers-list > ul > li[data-remembered]").first();
  await expect(remembered).toBeVisible({ timeout: 15_000 });
  await expect(remembered).toContainText("Remembered");
  await expect(remembered.locator("[data-remembered-from]")).toHaveText(/^Remembered from /);
  const title = (await remembered.locator("span > span").first().textContent())!.trim();
  expect(title.length).toBeGreaterThan(0);
  await expect(page.locator("#question-text")).toBeVisible();
  await expect(page.locator("#question-text")).not.toContainText(title);
  await checkRow(page, "c, questions with remembered answers");

  // The account page lists what is remembered; one item is forgotten, and stays gone.
  await page.goto("/account");
  const memory = page.getByRole("region", { name: "What we remember" });
  const items = memory.getByRole("list", { name: "What we remember" }).getByRole("listitem");
  await expect(items.first()).toBeVisible({ timeout: 15_000 });
  const count = await items.count();
  expect(count).toBeGreaterThan(1); // one is deleted below, and the list still has the rest
  await checkRow(page, "c, account, what we remember");
  const text = (await items
    .first()
    .getByRole("button", { name: /^Forget "/ })
    .getAttribute("aria-label"))!
    .replace(/^Forget "/, "")
    .replace(/"$/, "");
  const deleted = page.waitForResponse(
    (r) =>
      r.request().method() === "DELETE" && /\/api\/me\/preferences\/[0-9a-f-]{36}$/.test(r.url()),
  );
  await memory.getByRole("button", { name: `Forget "${text}"` }).click();
  expect((await deleted).status()).toBe(204);
  await page.reload();
  await expect(items.first()).toBeVisible({ timeout: 15_000 });
  await expect(items).toHaveCount(count - 1);
  await expect(memory.getByRole("button", { name: `Forget "${text}"` })).toHaveCount(0);
});

test("d: with the database down, saved searches say so plainly and searching still works", async ({
  page,
  context,
  request,
}) => {
  await signIn(context, request);
  await database(request, true); // back up in afterEach
  const health = await (await request.get(`${BACKEND}/api/health`)).json();
  expect(health.database).toBe("down");

  await page.goto("/my-searches");
  await expect(page.getByRole("heading", { level: 1, name: "My searches" })).toBeVisible();
  await expect(page.getByText(SAVED_UNAVAILABLE)).toBeVisible({ timeout: 15_000 });
  await checkRow(page, "d, my searches, database down");

  await startResearch(page);
  await finishedResults(page);
  await expect(page.getByText(NOT_SAVED)).toBeVisible();
  await checkRow(page, "d, results not saved");
});
