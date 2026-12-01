import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createMockService, parseBudget, parseRequest, resolve } from "./mockService";
import type { Brief } from "./types";

describe("mock request reader: budgets", () => {
  it("reads lakh amounts in every spelling", () => {
    expect(parseBudget("tv under 1 lakh")).toEqual({ min: null, max: 100000 });
    expect(parseBudget("tv under 1.5 lakhs")).toEqual({ min: null, max: 150000 });
    expect(parseBudget("tv under 2l")).toEqual({ min: null, max: 200000 });
  });

  it("reads a range, with plain and k amounts", () => {
    expect(parseBudget("phone between 10,000 and 15k")).toEqual({ min: 10000, max: 15000 });
  });

  it("reads a lower limit only when it is money", () => {
    expect(parseBudget("laptop above ₹50,000")).toEqual({ min: 50000, max: null });
    expect(parseBudget("laptop from rs 40000")).toEqual({ min: 40000, max: null });
    expect(parseBudget("laptop above 50000")).toBeNull();
  });
});

describe("mock request reader: leave-outs", () => {
  it("lists what the shopper wants left out", () => {
    const brief = parseRequest("laptop for coding, no Zenith, without touchscreen") as Brief;
    expect(brief.exclusions).toEqual(["Zenith", "touchscreen"]);
  });
});

describe("mock request reader: follow-up questions", () => {
  it("offers gadgets for a gift for dad", () => {
    expect(resolve({ text: "something for my dad" })).toEqual({
      kind: "follow-up",
      followUp: {
        question: "What kind of thing are you thinking of for your dad?",
        options: ["Smartwatch", "Phone", "Headphones", "Health product"],
      },
    });
  });

  it("asks what kind of product when the request names no one and no product", () => {
    expect(resolve({ text: "a nice gift" })).toEqual({
      kind: "follow-up",
      followUp: {
        question: "What kind of product do you have in mind?",
        options: ["Headphones", "Smartwatch", "Skincare"],
      },
    });
  });
});

describe("mock request service: saving the brief", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("gives the brief back unchanged after half its delay", async () => {
    const brief = parseRequest("laptop for coding under 70k") as Brief;
    let saved: Brief | null = null;
    void createMockService(700)
      .saveBrief(brief)
      .then((b) => {
        saved = b;
      });
    await vi.advanceTimersByTimeAsync(349);
    expect(saved).toBeNull();
    await vi.advanceTimersByTimeAsync(1);
    expect(saved).toBe(brief);
  });
});
