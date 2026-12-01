/** The mock re-rank data (US-23) for odd mock inputs: all weights 0, one product, a product with no score or price. */
import { describe, expect, it } from "vitest";
import { MOCK_BUDGET, mockRerank } from "./mockRerank";
import { rescore } from "./score";
import type { ProductResult, RubricItem } from "./types";

const product = (
  id: string,
  score: number | null,
  over: Partial<ProductResult> = {},
): ProductResult => ({
  id,
  name: `Laptop ${id}`,
  rank: 1,
  score,
  criteria: [{ criterionId: "cpu", label: "CPU speed", state: "verified", value: "Fast" }],
  offers: [{ store: "Store", price: 50000, checkedAt: null, stale: null, url: null }],
  ...over,
});

const rubric: RubricItem[] = [
  { criterionId: "cpu", title: "CPU speed", weight: 0 },
  { criterionId: "battery", title: "Battery life", weight: 0 },
];

describe("mockRerank", () => {
  it("with every weight 0 shares them equally, so the shown score still comes back", () => {
    const data = mockRerank([product("a", 70), product("b", 50)], rubric)!;
    const back = rescore(
      data.scored,
      rubric.map((r) => ({ key: r.criterionId, weight: r.weight })),
    );
    expect(back.map((s) => [s.productId, s.score])).toEqual([
      ["a", 70],
      ["b", 50],
    ]);
  });

  it("gives one product its shown score on every criterion, with no tilt", () => {
    const data = mockRerank(
      [product("a", 70)],
      [{ criterionId: "cpu", title: "CPU speed", weight: 5 }],
    )!;
    expect(data.scored).toEqual([
      { productId: "a", contributions: [{ criterionKey: "cpu", score: 7, state: "known" }] },
    ]);
  });

  it("leaves a product with no score unscored, and calls a criterion it has no row for estimated", () => {
    const data = mockRerank([product("a", 80), product("b", null)], rubric)!;
    expect(data.scored[1]).toEqual({
      productId: "b",
      contributions: [
        { criterionKey: "cpu", score: null, state: "known" },
        { criterionKey: "battery", score: null, state: "estimated" },
      ],
    });
    expect(data.scored[0]!.contributions[1]!.state).toBe("estimated");
  });

  it("reads the lowest offer that has a price, and the sourced stand-in when no offer has one", () => {
    const data = mockRerank(
      [
        product("a", 80, {
          offers: [
            { store: "One", price: null, checkedAt: null, stale: null, url: null },
            { store: "Two", price: 61000, checkedAt: null, stale: null, url: null },
          ],
        }),
        product("b", 60, {
          offers: [{ store: "One", price: null, checkedAt: null, stale: null, url: null }],
        }),
      ],
      rubric,
    )!;
    const priceOf = (id: string) =>
      data.checked[id]!.find((r) => r.attribute === "price_inr")!.values;
    expect(priceOf("a")).toEqual([61000]);
    expect(priceOf("b")).toEqual([71990]);
    expect(data.budget).toEqual(MOCK_BUDGET);
  });
});
