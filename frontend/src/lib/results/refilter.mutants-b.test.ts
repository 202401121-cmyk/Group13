/**
 * US-32 (S6-6): the browser's re-filter (refilter.ts from the budget's disputed sides on), on the cases mutation
 * testing found no test for: a disputed price on both sides of a budget, text, "contains" and "in" rules, yes-or-no
 * answers, sizes checked by version, the leave-outs a reason names, decide's own words kept for a rule, the reasons
 * kept, and the hint's ties and length. Each expectation is what
 * backend/app/decide (rules.py, units.py) gives for the same input. Made-up products only.
 */
import { describe, expect, it } from "vitest";
import {
  checkBudget,
  checkRule,
  compare,
  grouped,
  refilter,
  relaxationHint,
  uniqueExclusions,
} from "@/lib/results/refilter";
import type { CheckedRead, RerankRule } from "@/lib/results/types";

const rule = (
  r: Partial<RerankRule> & Pick<RerankRule, "attribute" | "operator" | "value">,
): RerankRule => ({
  id: `${r.attribute}_${r.operator}`,
  unit: null,
  sourceText: "the rule",
  active: true,
  ...r,
});

const read = (
  r: Partial<CheckedRead> & Pick<CheckedRead, "attribute" | "values">,
): CheckedRead => ({
  state: "known",
  unit: null,
  anyVersion: false,
  fromNames: 0,
  ...r,
});

const price = (values: number[]) =>
  read({ attribute: "price_inr", values, unit: "INR", state: "disputed" });

describe("a disputed price that no side keeps", () => {
  const band = { min: 50000, max: 80000, currency: "INR" };

  it("says none fits when one side is above the budget and one below", () => {
    expect(checkBudget(band, price([90000, 40000]))).toEqual({
      rule: "budget",
      verdict: "fail",
      reason: "Sources give ₹90,000 or ₹40,000, and none fits your ₹50,000 to ₹80,000 budget",
      attribute: "price_inr",
    });
  });

  it("says both are below the minimum when both sides are", () => {
    expect(checkBudget(band, price([30000, 40000])).reason).toBe(
      "Sources give ₹30,000 or ₹40,000, and both are below your ₹50,000 minimum",
    );
  });

  it("says all are above the budget when three sides are", () => {
    expect(
      checkBudget({ min: null, max: 80000, currency: "INR" }, price([90000, 95000, 99000])).reason,
    ).toBe("Sources give ₹90,000, ₹95,000 or ₹99,000, and all are above your ₹80,000 budget");
  });
});

describe("compare: numbers and their units", () => {
  it("reads a number in its read's unit: 1 kg is at least 900 g", () => {
    const heavy = rule({ attribute: "weight", operator: ">=", value: "900 g" });
    expect(compare(heavy, 1, read({ attribute: "weight", values: [1], unit: "kg" }))).toBe(true);
  });

  it("reads a number with no read at all in the attribute's unit", () => {
    expect(compare(rule({ attribute: "ram_gb", operator: ">=", value: 4 }), 8)).toBe(true);
  });

  it("can't compare text that holds no number with a number", () => {
    expect(compare(rule({ attribute: "ram_gb", operator: ">=", value: 8 }), "lots")).toBeNull();
  });

  it("counts two amounts exactly the tolerance apart as equal", () => {
    expect(compare(rule({ attribute: "x", operator: "==", value: 1e-9 }), 0)).toBe(true);
  });

  it("says a smaller number breaks an at-least rule", () => {
    expect(compare(rule({ attribute: "ram_gb", operator: ">=", value: 8 }), 4)).toBe(false);
  });

  it("checks == and != as numbers when both sides are plain numbers", () => {
    const ram = read({ attribute: "ram_gb", values: [16], unit: "gb" });
    expect(compare(rule({ attribute: "ram_gb", operator: "==", value: 16 }), 16, ram)).toBe(true);
    expect(compare(rule({ attribute: "ram_gb", operator: "==", value: 8 }), 4, ram)).toBe(false);
    expect(compare(rule({ attribute: "ram_gb", operator: "!=", value: 8 }), 12, ram)).toBe(true);
  });

  it("can't say two plain amounts in different kinds of unit are equal", () => {
    expect(
      compare(rule({ attribute: "size", operator: "==", value: "16 GB" }), "16 kg"),
    ).toBeNull();
  });

  it("can't compare a number with text holding two numbers", () => {
    expect(
      compare(rule({ attribute: "ram_gb", operator: "==", value: 16 }), "16 GB or 32 GB"),
    ).toBeNull();
  });
});

describe("compare: text", () => {
  it("matches text word for word, whatever the marks between the words", () => {
    expect(compare(rule({ attribute: "wifi", operator: "==", value: "Wi Fi" }), "wi-fi")).toBe(
      true,
    );
  });

  it("can't tell when text with a number doesn't match: Wi-Fi 6 is not Wi-Fi 6E", () => {
    expect(
      compare(rule({ attribute: "wifi", operator: "==", value: "Wi-Fi 6E" }), "Wi-Fi 6"),
    ).toBeNull();
  });

  it("can't tell when only the rule's text holds a number", () => {
    expect(
      compare(rule({ attribute: "colour", operator: "==", value: "Blue 2" }), "red"),
    ).toBeNull();
  });

  it("can't compare a value with no words", () => {
    expect(compare(rule({ attribute: "colour", operator: "==", value: "red" }), "!!!")).toBeNull();
  });

  it("can't compare a number with a word", () => {
    expect(compare(rule({ attribute: "wifi", operator: "==", value: "wifi" }), 5)).toBeNull();
  });

  it("says different words without numbers don't match, and != turns it round", () => {
    const red = rule({ attribute: "colour", operator: "==", value: "red" });
    expect(compare(red, "blue")).toBe(false);
    expect(compare({ ...red, operator: "!=" }, "blue")).toBe(true);
  });
});

describe("compare: contains", () => {
  const has = (value: string | string[]) =>
    rule({ attribute: "ports", operator: "contains", value });

  it("finds the rule's words in the value, as whole words", () => {
    expect(compare(has("USB C"), "Two USB-C ports")).toBe(true);
    expect(compare(has("USB C"), "HDMI only")).toBe(false);
  });

  it("needs every item of a list", () => {
    expect(compare(has(["usb c", "hdmi"]), "USB-C and HDMI")).toBe(true);
    expect(compare(has(["usb c", "hdmi"]), "USB-C port")).toBe(false);
  });

  it("can't tell for a number, a value with no words, or an item with no words", () => {
    expect(compare(has("5"), 5)).toBeNull();
    expect(compare(has("USB C"), "!!!")).toBeNull();
    expect(compare(has(["usb c", "!!"]), "USB-C port")).toBeNull();
  });
});

describe("compare: in and not_in", () => {
  const ram = read({ attribute: "ram_gb", values: [8], unit: "gb" });
  const oneOf = (value: string | string[], operator = "in") =>
    rule({ attribute: "ram_gb", operator, value });

  it("checks plain numbers as numbers: any one option keeps it", () => {
    expect(compare(oneOf(["8", "16"]), 8, ram)).toBe(true);
    expect(compare(oneOf(["16", "32"]), 8, ram)).toBe(false);
    expect(compare(oneOf(["8", "16"], "not_in"), 8, ram)).toBe(false);
  });

  it("can't tell when an option is in another kind of unit", () => {
    expect(compare(oneOf(["8 kg"]), 8, ram)).toBeNull();
    expect(compare(oneOf(["8", "8 kg"]), 8, ram)).toBeNull();
    expect(compare(oneOf(["8 kg"], "not_in"), 8, ram)).toBeNull();
  });

  it("checks as text when an option isn't a plain number", () => {
    expect(compare(oneOf(["8 GB", "many"]), "8 GB")).toBe(true);
    expect(compare(oneOf(["red"]), "Red")).toBe(true);
  });

  it("takes a single option as a list of one", () => {
    expect(compare(oneOf("red"), "Red")).toBe(true);
    expect(compare(oneOf("red", "not_in"), "Red")).toBe(false);
  });
});

describe("compare: a yes-or-no rule", () => {
  const ois = (operator: string) => rule({ attribute: "has_ois", operator, value: true });

  it("keeps == and != apart, and reads yes as true", () => {
    expect(compare(ois("=="), "yes")).toBe(true);
    expect(compare(ois("!="), false)).toBe(true);
    expect(compare(ois("!="), true)).toBe(false);
  });

  it("can't tell from an answer that isn't yes or no, or with any other operator", () => {
    expect(compare(ois("=="), "maybe")).toBeNull();
    expect(compare(ois(">="), true)).toBeNull();
  });
});

describe("checkRule: the reason a rule fails", () => {
  const ois = (operator: string, value: boolean | string = true) =>
    rule({ attribute: "has_ois", operator, value, sourceText: "with OIS" });
  const said = (raw: number | string | boolean, unit: string | null = null) =>
    read({ attribute: "has_ois", values: [raw], unit });

  it("says it doesn't for a no", () => {
    expect(checkRule(ois("=="), said(false)).reason).toBe('It fails "with OIS": it doesn\'t');
    expect(checkRule(ois("=="), said("no")).reason).toBe('It fails "with OIS": it doesn\'t');
  });

  it("says it does for a yes that breaks a != rule", () => {
    expect(checkRule(ois("!="), said(true)).reason).toBe('It fails "with OIS": it does');
  });

  it("quotes the value when the rule isn't yes or no", () => {
    expect(checkRule(ois("==", "yes"), said("no")).reason).toBe('It fails "with OIS": it has no');
    const ram = rule({ attribute: "ram_gb", operator: ">=", value: 8, sourceText: "8 GB RAM" });
    expect(checkRule(ram, read({ attribute: "ram_gb", values: [4], unit: "gb" })).reason).toBe(
      'It fails "8 GB RAM": it has 4 GB',
    );
  });

  it("can't tell from a disputed value with one side alone", () => {
    const ram = rule({ attribute: "ram_gb", operator: ">=", value: 8 });
    expect(
      checkRule(ram, read({ attribute: "ram_gb", values: [16], unit: "gb", state: "disputed" })),
    ).toMatchObject({ verdict: "unknown", reason: "Sources disagree on its RAM: one says 16 GB" });
  });

  it("passes a disputed value every side keeps, with no reason", () => {
    const ram = rule({ id: "ram", attribute: "ram_gb", operator: ">=", value: 8 });
    expect(
      checkRule(
        ram,
        read({ attribute: "ram_gb", values: [16, 32], unit: "gb", state: "disputed" }),
      ),
    ).toEqual({ rule: "ram", verdict: "pass", reason: "", attribute: "ram_gb" });
  });
});

describe("checkRule: which rules are checked by version", () => {
  const anyVersion = (
    attribute: string,
    values: (number | string)[],
    more: Partial<CheckedRead> = {},
  ) => read({ attribute, values, anyVersion: true, fromNames: 1, ...more });

  it("checks a size rule by version when only the rule names its unit", () => {
    const ram = rule({ attribute: "ram", operator: ">=", value: 16, unit: "GB" });
    expect(checkRule(ram, anyVersion("ram", [8, 16], { unit: "gb" })).verdict).toBe("pass");
  });

  it("reads only the claims for a contains rule", () => {
    const storage = rule({
      attribute: "storage_gb",
      operator: "contains",
      value: "512 GB",
      sourceText: "512 GB storage",
    });
    expect(checkRule(storage, anyVersion("storage_gb", ["256 GB", "512 GB"])).reason).toBe(
      'It fails "512 GB storage": it has 256 GB',
    );
  });

  it("reads only the claims for a rule in a unit we don't know", () => {
    const weight = rule({
      attribute: "weight",
      operator: ">=",
      value: 2,
      sourceText: "at least 2",
    });
    expect(checkRule(weight, anyVersion("weight", [1, 3])).reason).toBe(
      'It fails "at least 2": it has 1',
    );
    expect(checkRule(weight, anyVersion("weight", [1, 3], { state: "disputed" }))).toMatchObject({
      verdict: "unknown",
      reason: "Sources disagree on its weight: one says 1",
    });
  });

  it("reads only the claims for a rule whose value isn't a plain size", () => {
    const ram = rule({
      attribute: "ram_gb",
      operator: ">=",
      value: "16 GB+",
      sourceText: "16 GB+",
    });
    expect(checkRule(ram, anyVersion("ram_gb", [8, 32], { unit: "gb" })).reason).toBe(
      'It fails "16 GB+": it has 8 GB',
    );
    const options = rule({
      attribute: "ram_gb",
      operator: "in",
      value: ["16 GB", "lots"],
      sourceText: "16 GB",
    });
    expect(checkRule(options, anyVersion("ram_gb", ["8 GB", "16 GB"]))).toMatchObject({
      verdict: "unknown",
      reason: 'We couldn\'t compare its RAM ("8 GB") with "16 GB"',
    });
  });
});

describe("checkRule: sizes by version", () => {
  const atLeast16 = rule({
    id: "ram",
    attribute: "ram_gb",
    operator: ">=",
    value: 16,
    unit: "GB",
    sourceText: "at least 16 GB RAM",
  });
  const versions = (values: (number | string)[], fromNames = 0, state = "known") =>
    read({ attribute: "ram_gb", values, unit: "gb", anyVersion: true, fromNames, state });

  it("passes with no reason when a version keeps it", () => {
    expect(checkRule(atLeast16, versions([8, 16], 1))).toEqual({
      rule: "ram",
      verdict: "pass",
      reason: "",
      attribute: "ram_gb",
    });
  });

  it("names a claimed version plainly, and a named one as a name's", () => {
    expect(checkRule(atLeast16, versions([8]))).toMatchObject({
      verdict: "fail",
      reason: 'It fails "at least 16 GB RAM": it has 8 GB',
    });
    expect(checkRule(atLeast16, versions([8], 1)).reason).toBe(
      'It fails "at least 16 GB RAM": it has 8 GB, going by the name a source gave it, not a spec page',
    );
  });

  it("fails every version, a number before one written as text", () => {
    expect(checkRule(atLeast16, versions(["4 GB", 8])).reason).toBe(
      'It fails "at least 16 GB RAM" in every version we found: 8 GB and 4 GB',
    );
  });

  it("fails every version of a disputed value with two claims, or of one claim and a name", () => {
    const every = 'It fails "at least 16 GB RAM" in every version we found: 8 GB and 12 GB';
    expect(checkRule(atLeast16, versions([8, 12], 0, "disputed")).reason).toBe(every);
    expect(checkRule(atLeast16, versions([8, 12], 1)).reason).toBe(every);
  });

  it("can't tell when a version can't be compared", () => {
    expect(checkRule(atLeast16, versions([8, "lots"]))).toMatchObject({
      verdict: "unknown",
      reason: 'We couldn\'t compare its RAM ("lots") with "at least 16 GB RAM"',
    });
  });

  it("can't tell with no version at all", () => {
    expect(checkRule(atLeast16, versions([]))).toMatchObject({
      verdict: "unknown",
      reason: "We couldn't find its RAM, so we can't check \"at least 16 GB RAM\"",
    });
  });
});

describe("leave-outs", () => {
  const leftOut = (reason: string, exclusions?: { kind: string; value: string }[]) => {
    const data = {
      checked: {},
      held: [{ productId: "p1", group: "filtered_out" as const, reasons: [reason] }],
      budget: null,
      rules: [],
      ...(exclusions ? { exclusions } : {}),
    };
    return refilter(data, null, [], ["p1"]).get("p1")!;
  };

  it("keys a reason to the leave-out it names, in several words", () => {
    const got = leftOut("You ruled out Blue Fin", [{ kind: "brand", value: "Blue Fin" }]);
    expect([...got.blocked]).toEqual(["exclusion:0"]);
  });

  it("keys a reason that names no leave-out to a plain exclusion", () => {
    const got = leftOut("Left out for Kestrel", [{ kind: "brand", value: "Kestrel" }]);
    expect([...got.blocked]).toEqual(["exclusion"]);
    expect(got.held).toEqual({
      group: "filtered_out",
      reasons: ["Left out for Kestrel"],
      attribute: null,
    });
  });

  it("keys a reason that names nothing to a leave-out with no words", () => {
    expect([...leftOut("Held back", [{ kind: "feature", value: "!!!" }]).blocked]).toEqual([
      "exclusion:0",
    ]);
  });

  it("works with no leave-outs given", () => {
    expect([...leftOut("You ruled out Kestrel").blocked]).toEqual(["exclusion"]);
  });

  it("keeps each leave-out once", () => {
    expect(
      uniqueExclusions([
        { kind: "brand", value: "Kestrel" },
        { kind: "brand", value: "kestrel!" },
      ]),
    ).toEqual([{ key: "exclusion:0", value: "Kestrel", words: "kestrel" }]);
  });
});

describe("the hint", () => {
  it("counts one product as one", () => {
    expect(
      relaxationHint([new Set(["budget"])], { min: null, max: 50000, currency: "INR" }, []),
    ).toBe("Removing your ₹50,000 budget would let 1 product through.");
  });

  it("cuts a hint over 300 characters, with no space before the dots", () => {
    const long = `${"a".repeat(276)} ${"b".repeat(50)}`;
    const hint = relaxationHint([new Set(["long"]), new Set(["long"])], null, [
      rule({ id: "long", attribute: "x", operator: "==", value: "a", sourceText: long }),
    ]);
    expect(hint).toBe(`Dropping your rule "${"a".repeat(276)}...`);
  });
});

describe("close amounts and plain passes", () => {
  it("counts two amounts within a billionth of the larger one as equal", () => {
    expect(
      compare(rule({ attribute: "x", operator: "==", value: 407155000229243 }), 407154999822088),
    ).toBe(true);
  });

  it("passes a known value the rule keeps, with no reason", () => {
    const ram = rule({ id: "ram", attribute: "ram_gb", operator: ">=", value: 8 });
    expect(checkRule(ram, read({ attribute: "ram_gb", values: [16], unit: "gb" }))).toEqual({
      rule: "ram",
      verdict: "pass",
      reason: "",
      attribute: "ram_gb",
    });
  });

  it("can't tell with no value read, or a value read as unknown", () => {
    const ram = rule({ attribute: "ram_gb", operator: ">=", value: 8, sourceText: "8 GB RAM" });
    const reason = "We couldn't find its RAM, so we can't check \"8 GB RAM\"";
    expect(checkRule(ram, read({ attribute: "ram_gb", values: [] }))).toMatchObject({
      verdict: "unknown",
      reason,
    });
    expect(
      checkRule(ram, read({ attribute: "ram_gb", values: [16], unit: "gb", state: "unknown" })),
    ).toMatchObject({ verdict: "unknown", reason });
  });

  it("keeps at most 10 reasons", () => {
    const fails = Array.from({ length: 11 }, (_, i) => ({
      rule: `r${i}`,
      verdict: "fail" as const,
      reason: `reason ${i}`,
      attribute: null,
    }));
    expect(grouped(fails)!.reasons).toEqual(fails.slice(0, 10).map((c) => c.reason));
  });
});

describe("the hint: ties and length", () => {
  const budget = { min: null, max: 50000, currency: "INR" };

  it("gives a tie to the budget, before a rule", () => {
    const r = rule({ id: "r", attribute: "x", operator: "==", value: "a", sourceText: "an a" });
    expect(relaxationHint([new Set(["budget"]), new Set(["r"])], budget, [r])).toBe(
      "Removing your ₹50,000 budget would let 1 product through.",
    );
  });

  it("names a rule whatever its id", () => {
    const r = rule({ id: "S", attribute: "x", operator: "==", value: "a", sourceText: "short" });
    expect(relaxationHint([new Set(["S"])], null, [r])).toBe(
      'Dropping your rule "short" would let 1 product through.',
    );
  });

  it("keeps a hint of exactly 300 characters whole", () => {
    const text = "c".repeat(249);
    const r = rule({ id: "r", attribute: "x", operator: "==", value: "a", sourceText: text });
    const hint = relaxationHint([new Set(["r"]), new Set(["r"])], null, [r]);
    expect(hint).toBe(`Dropping your rule "${text}" would let 2 products through.`);
    expect(hint).toHaveLength(300);
  });
});

describe("decide's own words for a rule", () => {
  const sentence = "a light laptop with 8 GB RAM";
  const ram = rule({
    id: "ram",
    attribute: "ram_gb",
    operator: ">=",
    value: 8,
    sourceText: sentence,
  });
  const weight = rule({
    id: "weight",
    attribute: "weight_kg",
    operator: "<=",
    value: 1.5,
    sourceText: sentence,
  });
  const reads = [
    read({ attribute: "ram_gb", values: [16], unit: "gb" }),
    read({ attribute: "weight_kg", values: [2], unit: "kg" }),
  ];
  const decided = `It fails "${sentence}": it has 2000 g`;

  it("goes to the rule that fails, not one from the same words that passes", () => {
    const data = {
      checked: { p1: reads },
      held: [{ productId: "p1", group: "filtered_out" as const, reasons: [decided] }],
      budget: null,
      rules: [ram, weight],
    };
    expect(refilter(data, null, data.rules, ["p1"]).get("p1")!.held).toEqual({
      group: "filtered_out",
      reasons: [decided],
      attribute: "weight_kg",
    });
  });

  it("never goes to the budget", () => {
    const data = {
      checked: { p1: reads },
      held: [{ productId: "p1", group: "filtered_out" as const, reasons: [decided] }],
      budget: { min: null, max: 80000, currency: "INR" },
      rules: [weight],
    };
    expect(refilter(data, data.budget, data.rules, ["p1"]).get("p1")!.held).toEqual({
      group: "filtered_out",
      reasons: [decided],
      attribute: "weight_kg",
    });
  });

  it("keeps a leave-out's reason when a rule's own words aren't there", () => {
    const data = {
      checked: { p1: [read({ attribute: "ram_gb", values: [], state: "unknown" })] },
      held: [
        {
          productId: "p1",
          group: "filtered_out" as const,
          reasons: ["You ruled out Kestrel"],
        },
      ],
      budget: null,
      rules: [ram],
      exclusions: [{ kind: "brand", value: "Kestrel" }],
    };
    const got = refilter(data, null, data.rules, ["p1"]).get("p1")!;
    expect(got.held).toEqual({
      group: "filtered_out",
      reasons: ["You ruled out Kestrel"],
      attribute: null,
    });
    expect([...got.blocked]).toEqual(["ram", "exclusion:0"]);
  });
});
