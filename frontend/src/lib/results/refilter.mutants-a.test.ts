/**
 * US-32 (S6-6): the browser's filter, refilter.ts lines 46 to 347, on the cases its other tests leave open: every unit,
 * unit word, label and acronym in its tables, numbers in no unit or a unit we don't know, prices written with a mark or a scale word after them, text that only looks like a
 * price, how numbers, amounts and rupees are written, yes and no words, lists of values in a reason, and the budget's
 * edges. Each expectation is what the code gives today. Made-up values only.
 */
import { describe, expect, it } from "vitest";
import {
  amountText,
  attributeUnit,
  attributeWords,
  checkBudget,
  checkRule,
  compare,
  numberText,
  quantity,
  relaxationHint,
  rupees,
  unitKey,
  type Budget,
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

const inr = (min: number | null, max: number | null): Budget => ({ min, max, currency: "INR" });
const prices = (values: (number | string)[], state = "known") =>
  read({ attribute: "price_inr", values, state });
const pass = { rule: "budget", verdict: "pass", reason: "", attribute: "price_inr" };

describe("numbers compared in their units", () => {
  it("compares two numbers that have no unit at all", () => {
    const atLeast4 = rule({ attribute: "rating", operator: ">=", value: 4 });
    expect(compare(atLeast4, 5)).toBe(true);
    expect(compare(atLeast4, 3)).toBe(false);
  });

  it("compares two numbers in the same unit we don't know", () => {
    const cores = rule({ attribute: "cpu_cores", operator: ">=", value: 8, unit: "cores" });
    expect(compare(cores, 10, read({ attribute: "cpu_cores", values: [10], unit: "cores" }))).toBe(
      true,
    );
  });

  it("can't compare numbers in two different units we don't know", () => {
    const cores = rule({ attribute: "cpu_cores", operator: ">=", value: 8, unit: "cores" });
    expect(
      compare(cores, 10, read({ attribute: "cpu_cores", values: [10], unit: "threads" })),
    ).toBeNull();
  });
});

describe("an attribute in words", () => {
  it("drops a leading has or is", () => {
    expect(attributeWords("has_ois")).toBe("OIS");
    expect(attributeWords("is_waterproof")).toBe("waterproof");
  });
});

describe("reading a price from text", () => {
  it("reads a scale word with a dot after it", () => {
    expect(quantity("Rs 2 cr.")).toEqual({ number: 20_000_000, unit: "inr", plain: true });
  });

  it("reads a money mark after the number, with a dot after it", () => {
    expect(quantity("1,999 INR.")).toEqual({ number: 1999, unit: "inr", plain: true });
  });

  it("reads a rupee sign after the number", () => {
    expect(quantity("24,999 ₹")).toEqual({ number: 24_999, unit: "inr", plain: true });
  });

  it("reads MRP, and M.R.P. with dots, as rupees", () => {
    expect(quantity("MRP 999")).toEqual({ number: 999, unit: "inr", plain: true });
    expect(quantity("M.R.P. 999")).toEqual({ number: 999, unit: "inr", plain: true });
  });

  it("reads a dollar sign as dollars", () => {
    expect(quantity("$499")).toEqual({ number: 499, unit: "usd", plain: true });
  });

  it("keeps a word that isn't English, glued to the price, as other words", () => {
    expect(quantity("₹500é")).toEqual({ number: 500, unit: "inr", plain: false });
  });

  it("reads a scale word and then a money mark", () => {
    expect(quantity("25k INR")).toEqual({ number: 25_000, unit: "inr", plain: true });
  });

  it("keeps a unit word followed by a money mark as that unit", () => {
    expect(quantity("16 GB INR")).toEqual({ number: 16, unit: "gb", plain: false });
  });

  it("scales a number written with an exponent", () => {
    const tiny = quantity("₹0.0000001 lakh");
    expect(tiny?.unit).toBe("inr");
    expect(tiny?.plain).toBe(true);
    expect(tiny?.number).toBeCloseTo(0.01, 10);
  });

  it("scales a number with more decimals than the scale has zeros", () => {
    expect(quantity("₹1.2345k")).toEqual({ number: 1234.5, unit: "inr", plain: true });
  });

  it("reads a price ending in /- after its mark as only a price", () => {
    expect(quantity("500 INR /-")).toEqual({ number: 500, unit: "inr", plain: true });
  });

  it("reads no price from a scale word it isn't sure of", () => {
    expect(quantity("₹5 million")).toBeNull();
  });

  it("reads no price from a word glued to it, but does from a word after a space", () => {
    expect(quantity("₹500GB")).toBeNull();
    expect(quantity("₹500 GB")).toEqual({ number: 500, unit: "inr", plain: false });
  });

  it("reads a scaled price with a word glued after the scale word", () => {
    expect(quantity("₹25k only")).toEqual({ number: 25_000, unit: "inr", plain: false });
  });

  it("reads no price from a scale word on dollars", () => {
    expect(quantity("$25k")).toBeNull();
  });
});

describe("reading a number from a value", () => {
  it("reads nothing from a value that isn't text, a number or a yes/no", () => {
    expect(quantity(null)).toBeNull();
    expect(quantity(undefined)).toBeNull();
    expect(quantity(["16 GB"])).toBeNull();
    expect(quantity({ value: 16 })).toBeNull();
  });

  it("reads past a line break before or after the value", () => {
    expect(quantity("16 GB\n")).toEqual({ number: 16, unit: "gb", plain: true });
    expect(quantity("\n16 GB")).toEqual({ number: 16, unit: "gb", plain: true });
  });

  it("reads nothing when a line break comes between words and the number", () => {
    expect(quantity("Bluetooth\nversion 5")).toBeNull();
  });

  it("reads nothing from a number too large to hold", () => {
    expect(quantity(`1${"0".repeat(400)} GB`)).toBeNull();
  });

  it("reads a bare number in text as a number with no unit", () => {
    expect(quantity("16")).toEqual({ number: 16, unit: null, plain: true });
  });
});

describe("writing numbers and amounts", () => {
  it("writes a number with at most four decimals, without trailing zeros", () => {
    expect(numberText(1 / 3)).toBe("0.3333");
    expect(numberText(23.8)).toBe("23.8");
    expect(numberText(0.165)).toBe("0.165");
    expect(numberText(1.00001)).toBe("1");
  });

  it("writes an amount with no unit as the number alone", () => {
    expect(amountText(5, null)).toBe("5");
  });

  it("writes one day or week without the s, and every other amount as it is", () => {
    expect(amountText(1, "day")).toBe("1 day");
    expect(amountText(1, "week")).toBe("1 week");
    expect(amountText(2, "day")).toBe("2 days");
    expect(amountText(2, "week")).toBe("2 weeks");
    expect(amountText(1, "gb")).toBe("1 GB");
  });

  it("writes rupees: huge, below zero, with paise and without", () => {
    expect(rupees(1e15)).toBe("₹1000000000000000");
    expect(rupees(-500)).toBe("-₹500");
    expect(rupees(99.5)).toBe("₹99.50");
    expect(rupees(94_990)).toBe("₹94,990");
  });

  it("writes paise under ten with a leading zero", () => {
    expect(rupees(99.05)).toBe("₹99.05");
  });
});

describe("the budget in the hint's words", () => {
  const blocked = [new Set(["budget"])];

  it("names a budget in another currency", () => {
    expect(relaxationHint(blocked, { min: null, max: 500, currency: "USD" }, [])).toBe(
      "Removing your USD 500 budget would let 1 product through.",
    );
  });

  it("names a minimum alone", () => {
    expect(relaxationHint(blocked, inr(20_000, null), [])).toBe(
      "Removing your ₹20,000 minimum would let 1 product through.",
    );
  });

  it("names a minimum and a maximum", () => {
    expect(relaxationHint(blocked, inr(20_000, 50_000), [])).toBe(
      "Removing your ₹20,000 to ₹50,000 budget would let 1 product through.",
    );
  });
});

describe("a value in a reason", () => {
  it("writes a no as no", () => {
    const ois = rule({ attribute: "has_ois", operator: "==", value: true });
    expect(
      checkRule(ois, read({ attribute: "has_ois", values: [false], state: "disputed" })).reason,
    ).toBe("Sources disagree on its OIS: one says no");
  });

  it("writes a yes as yes", () => {
    const noOis = rule({ attribute: "has_ois", operator: "==", value: false });
    expect(
      checkRule(noOis, read({ attribute: "has_ois", values: [true], state: "disputed" })).reason,
    ).toBe("Sources disagree on its OIS: one says yes");
  });

  it("writes text as it was given, even under an attribute with a unit", () => {
    const ram = rule({ attribute: "ram_gb", operator: ">=", value: 16, unit: "GB" });
    expect(
      checkRule(ram, read({ attribute: "ram_gb", values: ["8 GB"], state: "disputed" })).reason,
    ).toBe("Sources disagree on its RAM: one says 8 GB");
  });

  it("trims text and keeps its first 80 characters", () => {
    const colour = rule({ attribute: "colour", operator: "==", value: "red" });
    const long = "a".repeat(90);
    expect(
      checkRule(colour, read({ attribute: "colour", values: [`  ${long}  `], state: "disputed" }))
        .reason,
    ).toBe(`Sources disagree on its colour: one says ${"a".repeat(80)}`);
  });
});

describe("lists of values in a reason", () => {
  const atLeast16 = rule({
    attribute: "ram_gb",
    operator: ">=",
    value: 16,
    unit: "GB",
    sourceText: "at least 16 GB RAM",
  });

  it("names a value the sources give twice once", () => {
    expect(
      checkRule(
        atLeast16,
        read({ attribute: "ram_gb", values: ["8 GB", "8 GB"], state: "disputed" }),
      ).reason,
    ).toBe('It fails "at least 16 GB RAM": sources give 8 GB');
  });

  it("names three sides with commas and an or", () => {
    expect(
      checkRule(
        atLeast16,
        read({ attribute: "ram_gb", values: ["4 GB", "8 GB", "12 GB"], state: "disputed" }),
      ).reason,
    ).toBe('It fails "at least 16 GB RAM": sources give 4 GB, 8 GB or 12 GB');
  });

  it("names three versions with commas and an and", () => {
    expect(
      checkRule(
        atLeast16,
        read({ attribute: "ram_gb", values: [12, 8, 4], unit: "gb", anyVersion: true }),
      ).reason,
    ).toBe('It fails "at least 16 GB RAM" in every version we found: 4 GB, 8 GB and 12 GB');
  });
});

describe("text with no words", () => {
  it("can't be compared with a word", () => {
    const red = rule({ attribute: "colour", operator: "==", value: "red" });
    expect(compare(red, "!!!")).toBeNull();
  });
});

describe("yes and no in text", () => {
  const ois = rule({ attribute: "has_ois", operator: "==", value: true });

  it.each([" Yes ", "yes", "true", "y"])("reads %j as yes", (said) => {
    expect(compare(ois, said)).toBe(true);
  });

  it.each(["no", "false", "n"])("reads %j as no", (said) => {
    expect(compare(ois, said)).toBe(false);
  });

  it("reads other words as neither", () => {
    expect(compare(ois, "maybe")).toBeNull();
  });
});

describe("the budget's edges", () => {
  it("passes a price equal to the maximum", () => {
    expect(checkBudget(inr(null, 50_000), prices([50_000, 40_000], "disputed"))).toEqual(pass);
  });

  it("passes prices above the minimum", () => {
    expect(checkBudget(inr(20_000, null), prices([30_000, 40_000], "disputed"))).toEqual(pass);
  });

  it("passes a price equal to the minimum", () => {
    expect(checkBudget(inr(20_000, null), prices([20_000, 30_000], "disputed"))).toEqual(pass);
    expect(checkBudget(inr(20_000, null), prices([20_000]))).toEqual(pass);
  });

  it("fails prices that are all below the minimum, saying so", () => {
    expect(checkBudget(inr(20_000, null), prices([10_000, 15_000], "disputed"))).toEqual({
      ...pass,
      verdict: "fail",
      reason: "Sources give ₹10,000 or ₹15,000, and both are below your ₹20,000 minimum",
    });
  });

  it("passes one price under the maximum", () => {
    expect(checkBudget(inr(null, 50_000), prices([40_000]))).toEqual(pass);
  });

  it("never holds a price below zero back as below a minimum the budget doesn't have", () => {
    expect(checkBudget(inr(null, 50_000), prices([-100]))).toEqual(pass);
    expect(checkBudget(inr(null, 50_000), prices([-100, 40_000], "disputed"))).toEqual(pass);
  });

  it("can't compare a price with a budget in another currency", () => {
    expect(checkBudget({ min: null, max: 500, currency: "USD" }, prices([400]))).toEqual({
      ...pass,
      verdict: "unknown",
      reason: "We can't compare its price with a budget in USD",
    });
  });

  it("can't tell when one side of a disputed price is text, which it names trimmed and short", () => {
    const said = "about forty thousand rupees ".repeat(4).trim();
    expect(checkBudget(inr(null, 50_000), prices([40_000, `  ${said}  `], "disputed"))).toEqual({
      ...pass,
      verdict: "unknown",
      reason: `Sources disagree: ₹40,000 or ${said.slice(0, 80)}`,
    });
  });
});

describe("every unit we convert", () => {
  // [the value as a source wrote it, the rule's unit, its operator, its value, what compare gives]
  const cases: [string, string, string, number, boolean][] = [
    ["2048 KB", "MB", ">=", 2, true],
    ["2048 MB", "GB", ">=", 2, true],
    ["2 lb", "g", ">=", 900, true],
    ["40 oz", "kg", ">=", 1.2, false],
    ["150 mm", "cm", ">=", 16, false],
    ["150 cm", "m", ">=", 1.6, false],
    ["2 m", "cm", ">=", 150, true],
    ["15.6 inch", "cm", ">=", 39, true],
    ["500 ms", "s", "<=", 1, true],
    ["30 s", "min", "<=", 1, true],
    ["30 min", "h", "<=", 1, true],
    ["30 h", "day", "<=", 1, false],
    ["10 day", "week", "<=", 1, false],
    ["2 week", "day", ">=", 14, true],
    ["500 Hz", "kHz", "<=", 1, true],
    ["500 kHz", "MHz", "<=", 1, true],
    ["500 MHz", "GHz", "<=", 1, true],
    ["3 GHz", "MHz", ">=", 2500, true],
    ["500 W", "kW", "<=", 1, true],
    ["2 kW", "W", ">=", 1500, true],
    ["500 Wh", "kWh", "<=", 1, true],
    ["2 kWh", "Wh", ">=", 1500, true],
    ["5000 mAh", "Ah", ">=", 4, true],
    ["4 Ah", "mAh", ">=", 5000, false],
    ["500 ml", "l", "<=", 1, true],
    ["2 l", "ml", ">=", 1500, true],
    ["40 celsius", "celsius", ">=", 30, true],
    ["40000 INR", "INR", "<=", 50_000, true],
    ["$40", "USD", "<=", 50, true],
  ];

  it.each(cases)("compares %s with %s %s %s", (have, unit, operator, value, kept) => {
    expect(compare(rule({ attribute: "size", operator, value, unit }), have)).toBe(kept);
  });
});

describe("every unit word", () => {
  const aliases: Record<string, string> = {
    kilobyte: "kb", kilobytes: "kb", megabyte: "mb", megabytes: "mb", gigabyte: "gb", gigabytes: "gb",
    terabyte: "tb", terabytes: "tb", gm: "g", gms: "g", gram: "g", grams: "g", kgs: "kg", kilogram: "kg",
    kilograms: "kg", lbs: "lb", pound: "lb", pounds: "lb", ounce: "oz", ounces: "oz", millimetre: "mm",
    millimetres: "mm", millimeter: "mm", millimeters: "mm", centimetre: "cm", centimetres: "cm", centimeter: "cm",
    centimeters: "cm", metre: "m", metres: "m", meter: "m", meters: "m", in: "inch", inches: "inch", '"': "inch",
    "″": "inch", "”": "inch", sec: "s", secs: "s", second: "s", seconds: "s", mins: "min", minute: "min",
    minutes: "min", hr: "h", hrs: "h", hour: "h", hours: "h", days: "day", weeks: "week", wk: "week", wks: "week",
    hertz: "hz", watt: "w", watts: "w", kilowatt: "kw", kilowatts: "kw", "₹": "inr", rs: "inr", rupee: "inr",
    rupees: "inr", litre: "l", litres: "l", liter: "l", liters: "l", ltr: "l", ltrs: "l", millilitre: "ml",
    millilitres: "ml", milliliter: "ml", milliliters: "ml", "°c": "celsius", "℃": "celsius", $: "usd",
    dollar: "usd", dollars: "usd",
  }; // prettier-ignore

  it.each(Object.entries(aliases))("reads %s as %s", (word, unit) => {
    expect(unitKey(word)).toBe(unit);
  });

  it("trims a unit and drops every dot at its end, and only there", () => {
    expect(unitKey(" GB ")).toBe("gb");
    expect(unitKey("GB..")).toBe("gb");
    expect(unitKey("sq.ft.")).toBe("sq.ft");
  });
});

describe("every unit's label", () => {
  const labels: Record<string, string> = {
    kb: "KB", mb: "MB", gb: "GB", tb: "TB", hz: "Hz", khz: "kHz", mhz: "MHz", ghz: "GHz", w: "W", kw: "kW",
    wh: "Wh", kwh: "kWh", mah: "mAh", l: "L", celsius: "°C", ah: "Ah", inr: "INR", usd: "USD", day: "days",
    week: "weeks",
  }; // prettier-ignore

  it.each(Object.entries(labels))("writes 2 %s as 2 %s", (unit, label) => {
    expect(amountText(2, unit)).toBe(`2 ${label}`);
  });
});

describe("every acronym", () => {
  const acronyms = [
    "ai", "anc", "bt", "cpu", "gps", "gpu", "hdd", "hdmi", "hdr", "ips", "lcd", "led", "nfc", "oled", "ois", "os",
    "ram", "sd", "ssd", "uhd", "usb", "va", "tn",
  ]; // prettier-ignore

  it.each(acronyms)("writes %s in capitals", (word) => {
    expect(attributeWords(word)).toBe(word.toUpperCase());
  });
});

describe("an attribute's unit and words", () => {
  it("knows only the units decide converts", () => {
    expect(attributeUnit("cpu_cores")).toBeNull();
    expect(attributeUnit("gb")).toBeNull();
    expect(attributeUnit("refresh_rate_hz")).toBe("hz");
  });

  it("drops the unit at the end, and skips empty parts", () => {
    expect(attributeWords("refresh_rate_hz")).toBe("refresh rate");
    expect(attributeWords("ram__gb")).toBe("RAM");
    expect(attributeWords("has_")).toBe("has");
    expect(attributeWords("gb_")).toBe("gb");
  });
});

describe("prices written in other ways", () => {
  it("reads Rs glued to the number, at the start or after a word", () => {
    expect(quantity("Rs999")).toEqual({ number: 999, unit: "inr", plain: true });
    expect(quantity("Price Rs999")).toEqual({ number: 999, unit: "inr", plain: false });
  });

  it("reads M.R.P. with spaces, without its last dot, or after a word", () => {
    expect(quantity("M. R. P. 999")).toEqual({ number: 999, unit: "inr", plain: true });
    expect(quantity("M.R.P 999")).toEqual({ number: 999, unit: "inr", plain: true });
    expect(quantity("Our M.R.P. 999")).toEqual({ number: 999, unit: "inr", plain: false });
  });

  it("reads a unit only right after the number", () => {
    expect(quantity("16 (GB)")).toEqual({ number: 16, unit: null, plain: false });
    expect(quantity("40 °C")).toEqual({ number: 40, unit: "celsius", plain: true });
    expect(quantity("500 (INR)")).toEqual({ number: 500, unit: null, plain: false });
  });

  it("takes a money mark only as a whole word", () => {
    expect(quantity("16 hrs approx")).toEqual({ number: 16, unit: "h", plain: false });
    expect(quantity("2 rsvps approx")).toEqual({ number: 2, unit: "rsvps", plain: false });
  });

  it("reads rupee and Rs after a scale word", () => {
    expect(quantity("5k rupee")).toEqual({ number: 5000, unit: "inr", plain: true });
    expect(quantity("5k Rs")).toEqual({ number: 5000, unit: "inr", plain: true });
  });

  it.each(["₹2,000 monthly", "₹999 per month", "₹999/month", "-₹500", "₹999 APPROX"])(
    "reads %s as no price",
    (said) => {
      expect(quantity(said)).toBeNull();
    },
  );
});

describe("numbers and rupees at their edges", () => {
  it("writes a whole number as JavaScript does, not with every digit of the float", () => {
    expect(numberText(123456789012345680000)).toBe("123456789012345680000");
  });

  it("groups lakhs and crores in twos", () => {
    expect(rupees(123456789)).toBe("₹12,34,56,789");
  });

  it("writes zero rupees without a minus", () => {
    expect(rupees(0)).toBe("₹0");
  });
});

describe("a number from a rule's attribute", () => {
  it("takes its unit from the attribute's name when the read has none", () => {
    const ram = rule({ attribute: "ram_gb", operator: ">=", value: 16 });
    expect(
      checkRule(ram, read({ attribute: "ram_gb", values: [8], state: "disputed" })).reason,
    ).toBe("Sources disagree on its RAM: one says 8 GB");
  });

  it("writes a price as rupees", () => {
    const price = rule({ attribute: "price_inr", operator: "<=", value: 30_000 });
    expect(
      checkRule(price, read({ attribute: "price_inr", values: [40_000], state: "disputed" }))
        .reason,
    ).toBe("Sources disagree on its price: one says ₹40,000");
  });
});

describe("a price that wasn't found", () => {
  it("can't tell from a read in another state, even with a number in it", () => {
    expect(checkBudget(inr(null, 50_000), prices([40_000], "missing"))).toEqual({
      ...pass,
      verdict: "unknown",
      reason: "We couldn't find its price",
    });
  });
});
