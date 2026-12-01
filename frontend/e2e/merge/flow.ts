/**
 * The merge tests' way to a running search (US-50): a typed request, intake by its keyword rules, the fixed questions
 * answered with their first quick reply, then "Start research" on the brief. A made-up request only.
 */
import { expect, type Page } from "@playwright/test";

export const REQUEST = "Laptop for coding under 80k";

/** From the home page to the results page, with the search just started. Gives the number of answers it gave. */
export async function startResearch(page: Page): Promise<number> {
  await page.goto("/");
  await page.getByLabel("Describe what you're looking for").fill(REQUEST);
  await page.getByRole("button", { name: /Start my research/ }).click();

  // Intake by its keyword rules: a laptop, then the criteria.
  await expect(page).toHaveURL(/\/research$/);
  await page.getByRole("button", { name: /Looks right/ }).click();
  await expect(page).toHaveURL(/\/s\/sess_[0-9a-f]{24}\/criteria$/, { timeout: 30_000 });
  await expect(page.getByRole("heading", { level: 1 })).toContainText(/What matters for/);
  await page.getByRole("button", { name: /Start the questions/ }).click();

  // The fixed questions: answer each with its first quick reply until the brief is ready.
  await expect(page).toHaveURL(/\/questions$/);
  const review = page.getByRole("link", { name: /Review your brief/ });
  let answers = 0;
  for (let i = 0; i < 20 && !(await review.isVisible()); i++) {
    const replies = page.getByRole("group", { name: /Quick replies/ }).last();
    await expect(review.or(replies)).toBeVisible({ timeout: 15_000 });
    if (await review.isVisible()) break;
    await replies.getByRole("button").first().click();
    answers += 1;
    await page.waitForTimeout(250); // the next question or the summary arrives
  }
  await expect(review).toBeVisible({ timeout: 15_000 });
  await review.click();

  await expect(page).toHaveURL(/\/brief$/);
  await page.getByRole("button", { name: /Start research/ }).click();
  await expect(page).toHaveURL(/\/results(\?search=srch_[0-9a-f]{24})?$/);
  return answers;
}
