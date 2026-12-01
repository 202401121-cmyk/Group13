/** The readability grade's edge cases: a word with no letters, a word with no vowels, and text with no words. */
import { describe, expect, it } from "vitest";
import { grade, syllables, wordCount } from "./readability";

describe("syllables", () => {
  it("counts none in a word with no letters at all", () => {
    expect(syllables("123")).toBe(0);
    expect(syllables("")).toBe(0);
  });

  it("counts one in a long word with no vowel group, never none", () => {
    expect(syllables("pfft")).toBe(1);
    expect(syllables("shh-hmm")).toBe(1);
  });
});

describe("wordCount", () => {
  it("counts no words in text without letters", () => {
    expect(wordCount("₹70,000 - 12/10")).toBe(0);
    expect(wordCount("")).toBe(0);
    expect(grade("₹70,000")).toBe(0);
  });
});
