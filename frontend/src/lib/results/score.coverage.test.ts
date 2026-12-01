/** Decide's weighted score in the browser (US-23): the edge cases the parity cases never reach. */
import { describe, expect, it } from "vitest";
import { normalizeWeights, pyRound, rescore, type ScoreInput } from "./score";

const product = (
  productId: string,
  scores: Record<string, number | null>,
  state = "known",
): ScoreInput => ({
  productId,
  contributions: Object.entries(scores).map(([criterionKey, score]) => ({
    criterionKey,
    score,
    state,
  })),
});

describe("normalizeWeights", () => {
  it("gives equal shares when every weight is 0", () => {
    expect(
      normalizeWeights([
        { key: "a", weight: 0 },
        { key: "b", weight: 0 },
      ]),
    ).toEqual(
      new Map([
        ["a", 0.5],
        ["b", 0.5],
      ]),
    );
  });
});

describe("rescore", () => {
  it("shares equally among the scored criteria when their own weights add up to 0", () => {
    // Only "a" has any score, and its weight is 0: "a" still counts, with the whole share.
    const out = rescore(
      [product("p1", { a: 8 }), product("p2", { a: 6 })],
      [
        { key: "a", weight: 0 },
        { key: "b", weight: 10 },
      ],
    );
    expect(out).toEqual([
      { productId: "p1", score: 80, coverage: 1 },
      { productId: "p2", score: 60, coverage: 1 },
    ]);
  });

  it("orders equal scores and coverage by product id, whatever order they came in", () => {
    const weights = [{ key: "a", weight: 5 }];
    const ids = (ps: ScoreInput[]) => rescore(ps, weights).map((s) => s.productId);
    expect(ids([product("p2", { a: 5 }), product("p1", { a: 5 })])).toEqual(["p1", "p2"]);
    expect(ids([product("p1", { a: 5 }), product("p2", { a: 5 })])).toEqual(["p1", "p2"]);
    expect(
      ids([product("p3", { a: 5 }), product("p1", { a: 5 }), product("p2", { a: 5 })]),
    ).toEqual(["p1", "p2", "p3"]);
  });

  it("keeps both rows of a product listed twice with the same scores, in the order given", () => {
    const out = rescore(
      [product("p1", { a: 5 }), product("p1", { a: 5 }), product("p0", { a: 5 })],
      [{ key: "a", weight: 5 }],
    );
    expect(out).toEqual([
      { productId: "p0", score: 50, coverage: 1 },
      { productId: "p1", score: 50, coverage: 1 },
      { productId: "p1", score: 50, coverage: 1 },
    ]);
  });

  it("scores all-zero scores 0, with coverage from the shares of the evidenced criteria", () => {
    const out = rescore(
      [
        {
          productId: "p1",
          contributions: [
            { criterionKey: "a", score: 0, state: "known" },
            { criterionKey: "b", score: 0, state: "estimated" },
          ],
        },
      ],
      [
        { key: "a", weight: 3 },
        { key: "b", weight: 1 },
      ],
    );
    expect(out).toEqual([{ productId: "p1", score: 0, coverage: 0.75 }]);
  });
});

describe("pyRound", () => {
  it("leaves a whole number too large for a fraction as it is", () => {
    expect(pyRound(2 ** 60, 2)).toBe(2 ** 60);
    expect(pyRound(-(2 ** 53), 4)).toBe(-(2 ** 53));
  });

  it("rounds the smallest subnormal numbers to 0", () => {
    expect(pyRound(Number.MIN_VALUE, 2)).toBe(0);
    expect(pyRound(-Number.MIN_VALUE * 3, 4)).toBe(-0);
  });
});
