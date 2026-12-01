/**
 * The product cards a search's result and a shared one are both made from (US-37 moved them into one card maker):
 * a number's unit comes from the first claim behind it that gives one, a product the result names but doesn't describe
 * is shown by its id, never invented, and a result with no decision shows nothing ranked.
 */
import { describe, expect, it } from "vitest";
import searchExample from "@contracts/examples/search_result.json";
import type { SearchResult } from "@/types/contracts/SearchResult";
import { resultFromSearch } from "./liveAdapter";

const example = searchExample as unknown as SearchResult;
const T0 = Date.parse(example.started_at);

function withWeight(units: (string | null)[]): SearchResult {
  const result = structuredClone(example);
  const summary = result.products.find((p) => p.product.id === "prd_nova_book_14")!;
  const weight = summary.values.find((v) => v.criterion_key === "weight")!;
  const ids = result.citations.slice(0, units.length).map((c) => c.claim_id);
  // The weight value rests on these claims now, so they are cited by it alone.
  for (const p of result.products)
    for (const v of p.values) {
      v.supporting_claim_ids = v.supporting_claim_ids.filter((id) => !ids.includes(id));
      v.conflicting_claim_ids = v.conflicting_claim_ids.filter((id) => !ids.includes(id));
    }
  Object.assign(weight, { state: "known", value: 1.4, score: null, supporting_claim_ids: ids });
  ids.forEach((id, i) => {
    result.citations.find((c) => c.claim_id === id)!.unit = units[i] ?? null;
  });
  return result;
}

const weightRow = (result: SearchResult) =>
  resultFromSearch(result, [], T0)
    .products.find((p) => p.id === "prd_nova_book_14")!
    .criteria.find((c) => c.criterionId === "weight")!;

describe("a value's unit", () => {
  it("comes from the first claim behind a number that gives one", () => {
    expect(weightRow(withWeight([null, "kg"]))).toMatchObject({ value: "1.4", unit: "kg" });
  });

  it("is left out when no claim behind it gives one", () => {
    const row = weightRow(withWeight([null, null]));
    expect(row.value).toBe("1.4");
    expect("unit" in row).toBe(false);
  });

  it("is never read for a score or words", () => {
    const row = resultFromSearch(example, [], T0).products[0]!.criteria[0]!;
    expect("unit" in row).toBe(false);
  });
});

describe("a product the result names but doesn't describe", () => {
  it("is shown by its id, held back or in a held card, and never given a made-up name", () => {
    const result = structuredClone(example);
    result.decision!.filtered.push({
      product_id: "prd_not_described",
      group: "filtered_out",
      reasons: ["It fails one of your must-haves"],
      rule_attribute: null,
    });
    const view = resultFromSearch(result, [], T0);
    expect(view.leftOut.map((p) => p.name)).toContain("prd_not_described");
    expect(view.rerank!.others.map((p) => p.name)).toContain("prd_not_described");
  });
});

describe("a result with no decision", () => {
  it("ranks nothing and holds nothing back", () => {
    const view = resultFromSearch({ ...example, decision: null }, [], T0);
    expect(view.products).toEqual([]);
    expect(view.leftOut).toEqual([]);
    expect(view.couldntCheck).toEqual([]);
    expect(view.rerank).toBeNull();
  });
});
