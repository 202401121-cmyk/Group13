/** A product name in the middle of a sentence keeps its acronyms. */
import { describe, expect, it } from "vitest";
import { inSentence } from "./text";

describe("inSentence", () => {
  it("lower-cases ordinary words and keeps acronyms as they are", () => {
    expect(inSentence("Smart TV")).toBe("smart TV");
    expect(inSentence("USB-C Hub")).toBe("USB-C hub");
  });

  it("lower-cases a one-letter capital, which is no acronym", () => {
    expect(inSentence("A Laptop")).toBe("a laptop");
  });
});
