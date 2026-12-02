/**
 * The merge tests' way to a running search (US-50): a typed request, intake by its keyword rules, the fixed questions
 * answered with their first quick reply, then "Start research" on the brief. A made-up request only.
 *
 * Options: `typed` answers the first question in words instead, typed in the box; `visit` is called on each page on
 * the way, by name, once it has drawn (the final journeys run axe there).
 */
import { expect, type Page } from "@playwright/test";

export const REQUEST = "Laptop for coding under 80k";

/** "3 of 9 settled" on the questions page, as a number; null once the questions are done and it has gone. */
async function settled(page: Page): Promise<number | null> {
  const line = page.getByText(/^\d+ of \d+ settled$/).first();
  if ((await line.count()) === 0) return null;
  const n = /^(\d+)/.exec((await line.textContent()) ?? "")?.[1];
  return n === undefined ? null : Number(n);
}

/** From the home page to the results page, with the search just started. Gives the number of answers it gave. */
export async function startResearch(
  page: Page,
  {
    typed,
    visit = async () => undefined,
  }: { typed?: string; visit?: (name: string) => Promise<unknown> } = {},
): Promise<number> {
  await page.goto("/");
  await expect(page.getByLabel("Describe what you're looking for")).toBeVisible();
  await visit("home");
  await page.getByLabel("Describe what you're looking for").fill(REQUEST);
  await page.getByRole("button", { name: /Start my research/ }).click();

  // Intake by its keyword rules: a laptop, then the criteria.
  await expect(page).toHaveURL(/\/research$/);
  await expect(page.getByRole("button", { name: /Looks right/ })).toBeVisible();
  await visit("what we understood");
  await page.getByRole("button", { name: /Looks right/ }).click();
  await expect(page).toHaveURL(/\/s\/sess_[0-9a-f]{24}\/criteria$/, { timeout: 30_000 });
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/What matters for/);
  await expect(page.getByRole("button", { name: /Start the questions/ })).toBeEnabled();
  await visit("criteria");
  await page.getByRole("button", { name: /Start the questions/ }).click();

  // The fixed questions: answer each with its first quick reply (the first in words, if asked) until the brief is ready.
  await expect(page).toHaveURL(/\/questions$/);
  const review = page.getByRole("link", { name: /Review your brief/ });
  let answers = 0;
  for (let i = 0; i < 20 && !(await review.isVisible()); i++) {
    const replies = page.getByRole("group", { name: /Quick replies/ }).last();
    await expect(review.or(replies)).toBeVisible({ timeout: 15_000 });
    if (await review.isVisible()) break;
    if (i === 0) await visit("questions");
    const before = (await settled(page)) ?? -1;
    if (typed && answers === 0) {
      const box = page.getByLabel("Or type your answer");
      await box.fill(typed);
      await box.press("Enter");
    } else await replies.getByRole("button").first().click();
    answers += 1;
    // Accepted: the interview has moved on (one more question settled), or the brief is ready.
    await expect
      .poll(
        async () => (await review.isVisible()) || ((await settled(page)) ?? Infinity) > before,
        {
          timeout: 15_000,
        },
      )
      .toBe(true);
    if (typed && answers === 1) {
      // The typed words are the first answer, no longer pending. The providers never answer here, so it counts at
      // the question's usual weight, and the page says so.
      const row = page.locator("#answers-list li").filter({ hasText: typed });
      await expect(row).toContainText("Answered");
      await expect(row).not.toContainText("Pending");
    }
  }
  await expect(review).toBeVisible({ timeout: 15_000 });
  await review.click();

  await expect(page).toHaveURL(/\/brief$/);
  await expect(page.getByRole("button", { name: /Start research/ })).toBeEnabled();
  await visit("brief");
  await page.getByRole("button", { name: /Start research/ }).click();
  await expect(page).toHaveURL(/\/results(\?search=srch_[0-9a-f]{24})?$/);
  return answers;
}
