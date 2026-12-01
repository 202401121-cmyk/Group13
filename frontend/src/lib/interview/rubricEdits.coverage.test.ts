import { describe, expect, it } from "vitest";
import { ALL_ZERO_NOTE, applyEdits } from "./rubricEdits";
import type { EditableRubric } from "./types";

const base: EditableRubric = {
  rules: [
    { id: "ram", words: "at least 16 GB RAM", active: true },
    { id: "weight", words: "under 1.5 kg", active: true },
  ],
  weights: [
    { key: "cpu", title: "CPU speed", weight: 6, share: 0.5 },
    { key: "battery", title: "Battery life", weight: 6, share: 0.5 },
  ],
  exclusions: [
    { kind: "brand", value: "Zenith", always: false },
    { kind: "brand", value: "Acme", always: false },
  ],
};

describe("applyEdits: only the named item changes", () => {
  it("switches one rule and leaves the others as they were", () => {
    const { rubric } = applyEdits(base, [{ kind: "switch_rule", ruleId: "weight", active: false }]);
    expect(rubric.rules).toEqual([
      { id: "ram", words: "at least 16 GB RAM", active: true },
      { id: "weight", words: "under 1.5 kg", active: false },
    ]);
  });

  it("replaces a leave-out already there in place, keeping the others and their order", () => {
    const { rubric } = applyEdits(base, [
      { kind: "add_exclusion", exclusion: { kind: "brand", value: "acme", always: true } },
    ]);
    expect(rubric.exclusions).toEqual([
      { kind: "brand", value: "Zenith", always: false },
      { kind: "brand", value: "acme", always: true },
    ]);
  });
});

describe("applyEdits: every weight at 0", () => {
  it("uses the usual weights, and 0 for a criterion the usual weights don't name", () => {
    const answer = applyEdits(
      base,
      [
        { kind: "set_weight", key: "cpu", weight: 0 },
        { kind: "set_weight", key: "battery", weight: 0 },
      ],
      { cpu: 4 },
    );
    expect(answer.note).toBe(ALL_ZERO_NOTE);
    expect(answer.rubric.weights).toEqual([
      { key: "cpu", title: "CPU speed", weight: 4, share: 1, origin: "standard" },
      { key: "battery", title: "Battery life", weight: 0, share: 0, origin: "standard" },
    ]);
  });
});
