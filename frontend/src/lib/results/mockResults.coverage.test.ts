/**
 * The mock results with a short rubric: a scenario that changes a criterion the rubric doesn't have changes nothing,
 * and a criterion it would name is null, never made up.
 */
import { describe, expect, it } from "vitest";
import { buildMockResult } from "./mockResults";
import type { ResearchInput, RubricItem } from "./types";

const ONE: RubricItem[] = [{ criterionId: "cpu", title: "CPU speed", weight: 8 }];
const TWO: RubricItem[] = [...ONE, { criterionId: "battery", title: "Battery life", weight: 6 }];

const input = (rubric: RubricItem[]): ResearchInput => ({
  sessionId: "sess_000000000000000000000000",
  category: "laptop",
  rubric,
  mustHaves: [],
  exclusions: [],
});

describe("buildMockResult with a short rubric", () => {
  it("a three-way tie names no separating criterion when the rubric has none", () => {
    const res = buildMockResult(input([]), "tie-three");
    expect(res.products.map((p) => [p.rank, p.separatingCriterion])).toEqual([
      [1, null],
      [1, null],
      [1, null],
    ]);
  });

  it("a dispute needs a second criterion: with one, every value stays verified", () => {
    const res = buildMockResult(input(ONE), "disputed");
    expect(res.products[0]!.criteria.map((c) => c.state)).toEqual(["verified"]);
    expect(res.products[0]!.confidence).toBe("medium");
  });

  it("'unknown' with no criteria marks nothing unknown", () => {
    const res = buildMockResult(input([]), "unknown");
    for (const p of res.products) {
      expect(p.criteria).toEqual([]);
      expect(p.unverified).toEqual([]);
    }
  });

  it("'estimated' needs a third criterion: with two, nothing is estimated", () => {
    const res = buildMockResult(input(TWO), "estimated");
    expect(res.products.flatMap((p) => p.criteria.map((c) => c.state))).not.toContain("estimated");
    expect(res.products[0]!.dataCoverage).toBe(62);
    expect(res.products[1]!.dataCoverage).toBeNull();
  });

  it("a product it couldn't check names no criterion when the rubric has none", () => {
    const res = buildMockResult(input([]), "couldnt-check");
    expect(res.couldntCheck).toEqual([
      { name: "Sample laptop F", reason: "Store pages didn't list its specs.", criterion: null },
    ]);
  });

  it("a withheld Reddit quote has no value to back when the rubric has none", () => {
    const res = buildMockResult(input([]), "withheld-quote");
    const claims = res.products.flatMap((p) => p.criteria.flatMap((c) => c.claims ?? []));
    expect(claims).toEqual([]);
  });

  it("a comment that may be promotional is labelled beside the reviews, and needs a value to back (US-36)", () => {
    const res = buildMockResult(input(ONE), "promotional");
    const claims = res.products[0]!.criteria[0]!.claims ?? [];
    expect(claims.map((c) => [c.source.typeLabel, c.promotional ?? false])).toEqual([
      ...claims.slice(0, -1).map(() => ["Review site", false]),
      ["Reddit", true],
    ]);
    expect(claims.at(-1)).toMatchObject({ promotionalReason: "promotional_wording" });
    expect(claims.at(-1)!.quote).toBeTruthy(); // a live run shows the quote, labelled, never hidden
    const none = buildMockResult(input([]), "promotional");
    expect(none.products.flatMap((p) => p.criteria.flatMap((c) => c.claims ?? []))).toEqual([]);
  });
});
