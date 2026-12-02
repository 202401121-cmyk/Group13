/**
 * US-50: on every merge to main, a shopper goes from a typed request through the interview to results, in a real
 * browser, against the real backend with fake LLM providers and a database in its memory (backend/tests/worst_case/
 * fake_stack.py). The providers never answer, so intake keeps to its rules and the interview to its fixed questions,
 * and the search's stub stages give a sample result. It types a made-up request only.
 *
 * Run by its own config (e2e/merge/playwright.merge.config.ts), which starts both servers. It skips itself without
 * MERGE_E2E=1, so `npm run test:e2e` (mock mode) never runs it.
 */
import { expect, test } from "@playwright/test";
import { startResearch } from "./flow";

test.skip(
  process.env["MERGE_E2E"] !== "1",
  "merge: run with e2e/merge/playwright.merge.config.ts and MERGE_E2E=1",
);

test("a shopper goes from a typed request through the interview to results", async ({ page }) => {
  const answers = await startResearch(page);
  expect(answers).toBeGreaterThan(0);

  // Results: the stub stages' sample ranking, with its best match.
  await expect(page.getByRole("heading", { name: "Best match" })).toBeVisible({ timeout: 60_000 });
});
