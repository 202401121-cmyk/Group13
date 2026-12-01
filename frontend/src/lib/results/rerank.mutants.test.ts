/**
 * US-32 (S6-6): the browser's re-rank (rerank.ts), on the cases mutation testing found no test for: a budget taken
 * away, added or moved, a budget in another currency, a result with no checked values, one weight changed, decide's
 * tier order, a shown product with nothing to score on, the hint's rules, and a result with no products at all. Made-up products only.
 */
import { describe, expect, it } from "vitest";
import { isOriginal, originalChoices, outcome } from "@/lib/results/rerank";
import { NO_SINGLE_CHANGE } from "@/lib/results/refilter";
import type { RerankData, RerankRule } from "@/lib/results/types";

const product = (id: string, a: number | null, b: number | null) => ({
  productId: id,
  contributions: [
    { criterionKey: "a", score: a, state: a === null ? "unknown" : "known" },
    { criterionKey: "b", score: b, state: b === null ? "unknown" : "known" },
  ],
});

function data(over: Partial<RerankData> = {}): RerankData {
  return {
    weights: [
      { criterionId: "a", title: "A", weight: 5 },
      { criterionId: "b", title: "B", weight: 5 },
    ],
    scored: [product("X", 8, 7), product("N", null, null)],
    tier: [],
    budget: { min: null, max: 80000, currency: "INR" },
    rules: [],
    checked: {},
    exclusions: [],
    held: [],
    others: [],
    canRefilter: true,
    ...over,
  };
}

describe("isOriginal: the budget", () => {
  it("is a change when the budget is taken away", () => {
    const d = data();
    expect(isOriginal(d, { ...originalChoices(d), budget: null })).toBe(false);
  });

  it("is a change when a budget is added to a result that had none", () => {
    const d = data({ budget: null });
    const budget = { min: null, max: 50000, currency: "INR" };
    expect(isOriginal(d, { ...originalChoices(d), budget })).toBe(false);
  });

  it("is a change when only the currency differs", () => {
    const d = data();
    const budget = { min: null, max: 80000, currency: "USD" };
    expect(isOriginal(d, { ...originalChoices(d), budget })).toBe(false);
    expect(isOriginal(d, { ...originalChoices(d), budget: { ...budget, currency: "INR" } })).toBe(
      true,
    );
  });
});

describe("outcome", () => {
  it("puts a product with nothing to score on after every scored one when the weights change", () => {
    const d = data({ budget: null });
    const o = outcome(d, { ...originalChoices(d), weights: { a: 10, b: 0 } });
    expect(o.shown.map((r) => [r.productId, r.score])).toEqual([
      ["X", 80],
      ["N", null],
    ]);
  });

  it("gives no hint for a result with no products at all", () => {
    const d = data({ scored: [] });
    expect(outcome(d, { ...originalChoices(d), weights: { a: 1, b: 9 } }).hint).toBeNull();
  });
});

const ramRule = (over: Partial<RerankRule> = {}): RerankRule => ({
  id: "ram",
  attribute: "ram_gb",
  operator: ">=",
  value: 8,
  unit: null,
  sourceText: "8 GB RAM",
  active: false,
  ...over,
});

describe("isOriginal: more budgets", () => {
  it("is the original when neither has a budget", () => {
    const d = data({ budget: null });
    expect(isOriginal(d, originalChoices(d))).toBe(true);
  });

  it("is a change when only the minimum moves", () => {
    const d = data({ budget: { min: 10000, max: 80000, currency: "INR" } });
    const budget = { min: 20000, max: 80000, currency: "INR" };
    expect(isOriginal(d, { ...originalChoices(d), budget })).toBe(false);
  });
});

describe("outcome: what changes", () => {
  it("ignores a budget change for a result with no checked values", () => {
    const d = data({ canRefilter: false });
    const budget = { min: null, max: 1000, currency: "INR" };
    expect(outcome(d, { ...originalChoices(d), budget }).changed).toBe(false);
  });

  it("re-ranks by the new score when one weight of two changes", () => {
    const d = data({ budget: null, scored: [product("Y", 6, 7), product("X", 8, 7)] });
    const o = outcome(d, { ...originalChoices(d), weights: { a: 10, b: 5 } });
    expect(o.shown.map((r) => r.productId)).toEqual(["X", "Y"]);
  });

  it("keeps decide's tier order when only the budget moves", () => {
    const tier = (id: string, a: number, b: number) => ({
      ...product(id, a, b),
      reasons: ["We couldn't find its price"],
      attributes: ["price_inr"],
    });
    const d = data({ scored: [], tier: [tier("T1", 6, 7), tier("T2", 8, 7)] });
    const budget = { min: null, max: 90000, currency: "INR" };
    const o = outcome(d, { ...originalChoices(d), budget });
    expect(o.tier.map((r) => r.productId)).toEqual(["T1", "T2"]);
  });
});

describe("outcome: the hint's rules", () => {
  it("names a rule the shopper switched on", () => {
    const d = data({
      budget: null,
      scored: [product("X", 8, 7)],
      rules: [ramRule()],
      checked: {
        X: [
          {
            attribute: "ram_gb",
            state: "known",
            values: [4],
            unit: "gb",
            anyVersion: false,
            fromNames: 0,
          },
        ],
      },
    });
    const o = outcome(d, { ...originalChoices(d), rulesOn: { ram: true } });
    expect(o.hint).toBe('Dropping your rule "8 GB RAM" would let 1 product through.');
  });

  it("never names a rule that is off", () => {
    const d = data({
      budget: null,
      scored: [],
      rules: [ramRule({ id: "exclusion" })],
      held: [{ productId: "p1", group: "filtered_out", reasons: ["Left out for Kestrel"] }],
    });
    expect(outcome(d, originalChoices(d)).hint).toBe(NO_SINGLE_CHANGE);
  });
});
