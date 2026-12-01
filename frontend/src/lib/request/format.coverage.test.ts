import { describe, expect, it } from "vitest";
import { validateBudget } from "./format";

describe("validateBudget", () => {
  it("refuses a zero amount on either side", () => {
    const refused = { ok: false, error: "Amounts must be more than ₹0." };
    expect(validateBudget("0", "")).toEqual(refused);
    expect(validateBudget("", "0")).toEqual(refused);
    expect(validateBudget("5,000", "0")).toEqual(refused);
  });
});
