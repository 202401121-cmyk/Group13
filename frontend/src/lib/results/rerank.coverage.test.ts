/** US-23: a weight the shopper's choices leave out counts as 0, never as decide's own weight. */
import { describe, expect, it } from "vitest";
import { buildMockResult } from "./mockResults";
import { originalChoices, outcome } from "./rerank";
import type { ResearchInput } from "./types";

const input: ResearchInput = {
  sessionId: "sess_000000000000000000000000",
  category: "laptop",
  rubric: [
    { criterionId: "cpu", title: "CPU speed", weight: 8 },
    { criterionId: "battery", title: "Battery life", weight: 6 },
    { criterionId: "keys", title: "Key comfort", weight: 4 },
  ],
  mustHaves: [],
  exclusions: [],
};

describe("outcome", () => {
  it("reads a criterion missing from the choices as weight 0, a change from decide's weights", () => {
    const data = buildMockResult(input, "refilter").rerank!;
    const missing = originalChoices(data);
    delete missing.weights["cpu"];
    const zero = originalChoices(data);
    zero.weights["cpu"] = 0;
    const o = outcome(data, missing);
    expect(o.changed).toBe(true);
    expect(o.shown).toEqual(outcome(data, zero).shown);
    expect(o.shown).not.toEqual(outcome(data, originalChoices(data)).shown);
  });
});
