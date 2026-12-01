/**
 * The filter again, in the browser (US-23): the cases decide's port meets less often. Numbers with money marks and
 * scales, units on one side only, text and list rules, disputed values and versions, budgets in another currency or
 * with one end, leave-outs and long hints. Made-up products and values only.
 */
import { describe, expect, it } from "vitest";
import type { CheckedRead, RerankRule } from "./types";
import {
  amountText,
  attributeUnit,
  attributeWords,
  checkBudget,
  checkRule,
  compare,
  numberText,
  quantity,
  refilter,
  relaxationHint,
  rupees,
  uniqueExclusions,
  type Budget,
} from "./refilter";

const rule = (over: Partial<RerankRule> = {}): RerankRule => ({
  id: "r1",
  attribute: "ram_gb",
  operator: ">=",
  value: 8,
  unit: "GB",
  sourceText: "at least 8 GB RAM",
  active: true,
  ...over,
});

const read = (
  values: (number | string | boolean)[],
  over: Partial<CheckedRead> = {},
): CheckedRead => ({
  attribute: "ram_gb",
  state: "known",
  values,
  unit: null,
  anyVersion: false,
  fromNames: 0,
  ...over,
});

const INR = (min: number | null, max: number | null): Budget => ({ min, max, currency: "INR" });
const price = (values: (number | string | boolean)[], state = "known") =>
  read(values, { attribute: "price_inr", state, unit: "INR" });

describe("attribute names", () => {
  it("finds no unit in a one-word attribute or one ending in a word that isn't a unit", () => {
    expect(attributeUnit("weight")).toBeNull();
    expect(attributeUnit("screen_size")).toBeNull();
    expect(attributeUnit("battery_mah")).toBe("mah");
  });

  it("keeps an attribute with no words as it is", () => {
    expect(attributeWords("__")).toBe("__");
    expect(attributeWords("has_ois")).toBe("OIS");
  });
});

describe("quantity", () => {
  it("reads only text and finite numbers", () => {
    expect(quantity(true)).toBeNull();
    expect(quantity(Number.POSITIVE_INFINITY)).toBeNull();
    expect(quantity({ amount: 5 })).toBeNull();
    expect(quantity(12)).toEqual({ number: 12, unit: null, plain: true });
  });

  it("reads no number from text split over lines, or too big to hold", () => {
    expect(quantity("16 GB\nfast")).toBeNull();
    expect(quantity("Size:\n16 GB")).toEqual({ number: 16, unit: "gb", plain: false });
    expect(quantity("1".padEnd(400, "0"))).toBeNull();
  });

  it("reads MRP as rupees, written plainly or with points", () => {
    expect(quantity("MRP 24,999")).toEqual({ number: 24999, unit: "inr", plain: true });
    expect(quantity("M.R.P. 24,999")).toEqual({ number: 24999, unit: "inr", plain: true });
  });

  it("reads a money mark after the number, or after its scale word", () => {
    expect(quantity("24,999 INR")).toEqual({ number: 24999, unit: "inr", plain: true });
    expect(quantity("25k INR")).toEqual({ number: 25000, unit: "inr", plain: true });
    expect(quantity("₹24,999 INR")).toEqual({ number: 24999, unit: "inr", plain: true });
  });

  it("scales a number too big to write out in full", () => {
    expect(quantity(`₹${"1".padEnd(22, "0")} lakh`)).toEqual({
      number: 1e26,
      unit: "inr",
      plain: true,
    });
  });

  it("refuses a price glued to a word, and a scaled amount in another currency", () => {
    expect(quantity("₹24999abc")).toBeNull();
    expect(quantity("$25k")).toBeNull();
  });
});

describe("numbers and money in words", () => {
  it("writes a number that isn't finite as it is", () => {
    expect(numberText(Number.POSITIVE_INFINITY)).toBe("Infinity");
    expect(numberText(Number.NaN)).toBe("NaN");
  });

  it("writes an amount with no unit, and one day or week in the singular", () => {
    expect(amountText(5, null)).toBe("5");
    expect(amountText(1, "day")).toBe("1 day");
    expect(amountText(1, "week")).toBe("1 week");
    expect(amountText(2, "day")).toBe("2 days");
  });

  it("writes rupees that are negative, have paise, are too big to group or aren't finite", () => {
    expect(rupees(-1500)).toBe("-₹1,500");
    expect(rupees(10.5)).toBe("₹10.50");
    expect(rupees(1e15)).toBe("₹1000000000000000");
    expect(rupees(Number.POSITIVE_INFINITY)).toBe("₹Infinity");
  });
});

describe("checkBudget", () => {
  it("can't compare a price with a budget in another currency", () => {
    expect(checkBudget({ min: null, max: 500, currency: "USD" }, price([400]))).toEqual({
      rule: "budget",
      verdict: "unknown",
      reason: "We can't compare its price with a budget in USD",
      attribute: "price_inr",
    });
  });

  it("can't tell when sources give a price that isn't a number", () => {
    expect(checkBudget(INR(null, 70000), price([65000, "about 60k "], "disputed")).reason).toBe(
      "Sources disagree: ₹65,000 or about 60k",
    );
  });

  it("names every side when all are above the budget, or all below the minimum", () => {
    expect(checkBudget(INR(null, 50000), price([60000, 65000, 70000], "disputed")).reason).toBe(
      "Sources give ₹60,000, ₹65,000 or ₹70,000, and all are above your ₹50,000 budget",
    );
    expect(checkBudget(INR(50000, null), price([30000, 40000], "disputed"))).toMatchObject({
      verdict: "fail",
      reason: "Sources give ₹30,000 or ₹40,000, and both are below your ₹50,000 minimum",
    });
  });

  it("says none fits when sides fall above and below the budget", () => {
    expect(checkBudget(INR(50000, 60000), price([40000, 70000], "disputed")).reason).toBe(
      "Sources give ₹40,000 or ₹70,000, and none fits your ₹50,000 to ₹60,000 budget",
    );
  });
});

describe("compare", () => {
  it("compares plain numbers with no unit at all", () => {
    expect(compare(rule({ attribute: "rating", unit: null, value: 4 }), 5)).toBe(true);
  });

  it("gives a bare value the rule's unit, and can't compare a unit it doesn't know with none", () => {
    expect(compare(rule({ attribute: "storage", unit: "GB", value: 256 }), 512)).toBe(true);
    expect(compare(rule({ attribute: "storage", unit: "widgets", value: 2 }), 3)).toBeNull();
  });

  it("can't compare a value or target that holds no number", () => {
    expect(compare(rule({ value: "lots" }), 16)).toBeNull();
    expect(compare(rule(), "plenty")).toBeNull();
  });

  it("matches text, and can't tell text with a number apart from another", () => {
    const wifi = rule({ attribute: "wifi", operator: "==", value: "Wi-Fi 6E", unit: null });
    expect(compare(wifi, "Wi-Fi 6")).toBeNull();
    const colour = rule({ attribute: "colour", operator: "==", value: "red", unit: null });
    expect(compare(colour, "blue")).toBe(false);
    expect(compare(colour, "!!!")).toBeNull();
  });

  it("compares equal numbers after units, and none across dimensions", () => {
    expect(compare(rule({ operator: "==", value: 16 }), 16)).toBe(true);
    expect(
      compare(rule({ attribute: "memory", operator: "==", value: "16 GB", unit: null }), "2 kg"),
    ).toBeNull();
    expect(compare(rule({ operator: "==", value: 16 }), "about 16")).toBeNull();
  });

  it("checks a list of options as numbers or as text", () => {
    expect(compare(rule({ operator: "in", value: ["8", "16"] }), 16)).toBe(true);
    expect(compare(rule({ operator: "in", value: ["8", "12"] }), 16)).toBe(false);
    expect(
      compare(
        rule({ attribute: "memory", operator: "in", value: ["8 GB", "2 kg"], unit: null }),
        "16 GB",
      ),
    ).toBeNull();
    expect(
      compare(
        rule({ attribute: "colour", operator: "in", value: ["red", "blue"], unit: null }),
        "Blue",
      ),
    ).toBe(true);
    expect(
      compare(rule({ attribute: "colour", operator: "not_in", value: "red", unit: null }), "red"),
    ).toBe(false);
    expect(compare(rule({ operator: "not_in", value: ["8"] }), true)).toBeNull();
  });

  it("checks that text contains each word or phrase", () => {
    const ports = (value: string | string[]) =>
      rule({
        attribute: "ports",
        operator: "contains",
        value,
        unit: null,
        sourceText: "with USB-C",
      });
    expect(compare(ports(["usb c", "hdmi"]), "USB-C, HDMI and a card slot")).toBe(true);
    expect(compare(ports("thunderbolt"), "USB-C, HDMI")).toBe(false);
    expect(compare(ports("hdmi"), 3)).toBeNull();
    expect(compare(ports("hdmi"), "—")).toBeNull();
    expect(compare(ports(["hdmi", "!!"]), "HDMI")).toBeNull();
  });

  it("can't compare a yes-or-no rule with an order, or a list with one value", () => {
    expect(
      compare(rule({ attribute: "has_ois", operator: ">=", value: true, unit: null }), true),
    ).toBeNull();
    expect(compare(rule({ operator: "==", value: ["8", "16"] }), 16)).toBeNull();
  });
});

describe("checkRule", () => {
  it("names the attribute's unit when the read has none", () => {
    expect(checkRule(rule(), read([4])).reason).toBe('It fails "at least 8 GB RAM": it has 4 GB');
  });

  it("says no in words for a yes-or-no rule read as text", () => {
    const ois = rule({
      attribute: "has_ois",
      operator: "==",
      value: true,
      unit: null,
      sourceText: "with OIS",
    });
    expect(checkRule(ois, read(["no"], { attribute: "has_ois" })).reason).toBe(
      'It fails "with OIS": it doesn\'t',
    );
    const noOis = { ...ois, value: false, sourceText: "without OIS" };
    expect(checkRule(noOis, read(["yes"], { attribute: "has_ois" })).reason).toBe(
      'It fails "without OIS": it does',
    );
  });

  it("can't tell from a disputed value with one side, and names every side that fails", () => {
    expect(checkRule(rule(), read([8], { state: "disputed" })).reason).toBe(
      "Sources disagree on its RAM: one says 8 GB",
    );
    expect(checkRule(rule(), read([4, 6], { state: "disputed" })).reason).toBe(
      'It fails "at least 8 GB RAM": sources give 4 GB or 6 GB',
    );
  });

  it("reads only the claims' values for a rule it doesn't check by version", () => {
    const ois = rule({
      attribute: "has_ois",
      operator: "==",
      value: true,
      unit: null,
      sourceText: "with OIS",
    });
    const r = read([true, false], { attribute: "has_ois", anyVersion: true, fromNames: 1 });
    expect(checkRule(ois, r).verdict).toBe("pass");
  });

  it("checks each version against a list of sizes", () => {
    const r = read([4, 16], { anyVersion: true });
    expect(checkRule(rule({ operator: "in", value: ["8", "16"] }), r).verdict).toBe("pass");
  });

  it("can't tell from a version it can't compare, or with no versions at all", () => {
    expect(checkRule(rule(), read(["lots"], { anyVersion: true }))).toMatchObject({
      verdict: "unknown",
      reason: 'We couldn\'t compare its RAM ("lots") with "at least 8 GB RAM"',
    });
    expect(checkRule(rule(), read([], { anyVersion: true })).reason).toBe(
      "We couldn't find its RAM, so we can't check \"at least 8 GB RAM\"",
    );
  });

  it("names one version that fails without saying it came from a name", () => {
    expect(checkRule(rule(), read([4], { anyVersion: true })).reason).toBe(
      'It fails "at least 8 GB RAM": it has 4 GB',
    );
  });

  it("names a value once when every disputed side gives the same one", () => {
    expect(checkRule(rule(), read([4, 4], { state: "disputed" })).reason).toBe(
      'It fails "at least 8 GB RAM": sources give 4 GB',
    );
  });

  it("lists text versions after the sizes, in the order found", () => {
    expect(checkRule(rule(), read(["4 GB", "3 GB", 6], { anyVersion: true })).reason).toBe(
      'It fails "at least 8 GB RAM" in every version we found: 6 GB, 4 GB and 3 GB',
    );
  });

  it("lists every failing version, smallest first and text last", () => {
    expect(checkRule(rule(), read(["4 GB", 6, 2], { anyVersion: true })).reason).toBe(
      'It fails "at least 8 GB RAM" in every version we found: 2 GB, 6 GB and 4 GB',
    );
  });
});

describe("leave-outs and the hint", () => {
  it("keeps each leave-out once, however it is written", () => {
    expect(
      uniqueExclusions([
        { kind: "brand", value: "Kestrel" },
        { kind: "brand", value: "kestrel!" },
        { kind: "feature", value: "Kestrel" },
      ]),
    ).toEqual([
      { key: "exclusion:0", value: "Kestrel", words: "kestrel" },
      { key: "exclusion:2", value: "Kestrel", words: "kestrel" },
    ]);
  });

  it("keeps a product held for a reason no rule gives, blocked by a leave-out, with no exclusions given", () => {
    const out = refilter(
      {
        checked: { p1: [price([50000])] },
        held: [{ productId: "p1", group: "filtered_out", reasons: ["Not sold in India"] }],
        budget: INR(null, 70000),
        rules: [],
      },
      INR(null, 70000),
      [],
      ["p1"],
    );
    expect(out.get("p1")).toEqual({
      held: { group: "filtered_out", reasons: ["Not sold in India"], attribute: null },
      blocked: new Set(["exclusion"]),
    });
  });

  it("names a budget in another currency, a minimum alone, or none at all", () => {
    const one = [new Set(["budget"])];
    expect(relaxationHint(one, { min: null, max: 500, currency: "USD" }, [])).toBe(
      "Removing your USD 500 budget would let 1 product through.",
    );
    expect(relaxationHint(one, INR(50000, null), [])).toBe(
      "Removing your ₹50,000 minimum would let 1 product through.",
    );
    expect(relaxationHint(one, INR(null, null), [])).toBe(
      "Removing your ₹0 minimum would let 1 product through.",
    );
  });

  it("cuts a hint that would run too long", () => {
    const long = rule({ sourceText: "a very long rule ".repeat(30).trim() });
    const hint = relaxationHint([new Set(["r1"])], null, [long]);
    expect(hint).toHaveLength(300);
    expect(hint.endsWith("...")).toBe(true);
    expect(hint.startsWith('Dropping your rule "a very long rule')).toBe(true);
  });
});
