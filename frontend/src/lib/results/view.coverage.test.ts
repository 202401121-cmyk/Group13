/** The results screens' plain helpers on the inputs the screens rarely give: no time, a bad time, no rank, many ties. */
import { describe, expect, it } from "vitest";
import type { Brief } from "@/lib/request/types";
import type { ProductResult } from "./types";
import {
  formatCheckTime,
  researchInput,
  shortDay,
  sourceDateLabel,
  tieGroups,
  tiesFor,
} from "./view";

const product = (id: string, rank: number | null): ProductResult => ({
  id,
  name: `Phone ${id}`,
  rank,
  criteria: [],
  offers: [],
});

describe("dates the screens show", () => {
  it("shortDay says nothing for a missing or unreadable time, and the UTC day for a good one", () => {
    expect(shortDay(null)).toBeNull();
    expect(shortDay(undefined)).toBeNull();
    expect(shortDay("")).toBeNull();
    expect(shortDay("not a date")).toBeNull();
    expect(shortDay("2026-11-15T23:30:00Z")).toBe("15 Nov");
  });

  it("sourceDateLabel skips an unreadable publish date and says nothing when neither date is usable", () => {
    expect(sourceDateLabel("yesterday", "2026-10-03T08:00:00Z")).toBe("Checked 3 Oct 2026");
    expect(sourceDateLabel("yesterday", "soon")).toBeNull();
    expect(sourceDateLabel(null, null)).toBeNull();
  });

  it("formatCheckTime says nothing for an unreadable time", () => {
    expect(formatCheckTime("garbage")).toBeNull();
    expect(formatCheckTime(null)).toBeNull();
    expect(formatCheckTime("2026-10-03T08:00:00Z")).toMatch(/3 Oct/);
  });
});

describe("researchInput", () => {
  it("calls the category 'product' when the brief names none", () => {
    const brief: Brief = {
      product: null,
      usedFor: null,
      budget: null,
      region: null,
      mustHaves: ["5G"],
      exclusions: ["Brand X"],
      source: "model",
    };
    expect(researchInput(`sess_${"b".repeat(24)}`, brief, [])).toEqual({
      sessionId: `sess_${"b".repeat(24)}`,
      category: "product",
      rubric: [],
      mustHaves: ["5G"],
      exclusions: ["Brand X"],
      scenario: undefined,
    });
  });
});

describe("ties", () => {
  it("names no tie for a product without a rank, even beside other unranked products", () => {
    const a = product("a", null);
    const b = product("b", null);
    expect(tiesFor([a, b], a)).toEqual([]);
  });

  it("orders several tie groups best rank first, whatever order the products came in", () => {
    const products = [
      { ...product("a", 3), separatingCriterion: "Battery" },
      { ...product("b", 3), separatingCriterion: "Battery" },
      { ...product("c", 1), separatingCriterion: "Camera" },
      product("d", 1),
      product("e", 2),
      product("f", null),
    ];
    const groups = tieGroups(products);
    expect(groups.map((g) => g.rank)).toEqual([1, 3]);
    expect(groups[0]!.products.map((p) => p.id)).toEqual(["c", "d"]);
    expect(groups[0]!.criteria).toEqual(["Camera"]);
    expect(groups[1]!.criteria).toEqual(["Battery"]); // named once, though both say it
  });
});
