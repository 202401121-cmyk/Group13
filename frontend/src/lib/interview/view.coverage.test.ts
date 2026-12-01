import { describe, expect, it } from "vitest";
import type { Step } from "./types";
import { rememberedFromText, stepDisplay } from "./view";

const rephrase = (note: string | null): Step => ({
  kind: "rephrase",
  criterionId: "cpu",
  question: "CPU speed: how much does it matter to you?",
  note,
  why: null,
  replies: ["Low", "Medium", "High"],
  terms: [],
});

describe("rememberedFromText", () => {
  it("says 'an earlier search' when the day can't be read", () => {
    expect(rememberedFromText("not-a-date")).toBe("Remembered from an earlier search");
  });
});

describe("stepDisplay: a rephrase", () => {
  it("keeps the question as the heading when the rephrase only repeats it", () => {
    expect(stepDisplay(rephrase("cpu speed: how much does it matter to you."))).toEqual({
      note: null,
      label: "Asked another way",
      heading: "CPU speed: how much does it matter to you?",
      question: null,
    });
  });

  it("keeps the question as the heading when the rephrase has no words", () => {
    expect(stepDisplay(rephrase(null))).toEqual({
      note: null,
      label: "Asked another way",
      heading: "CPU speed: how much does it matter to you?",
      question: null,
    });
  });
});
