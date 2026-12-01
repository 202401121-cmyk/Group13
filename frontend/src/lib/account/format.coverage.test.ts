/** The My searches filter for a saved search with no category: only its request and best match can match. */
import { describe, expect, it } from "vitest";
import { matchesFilter } from "./format";
import type { SavedSearchItem } from "./types";

const uncategorised: SavedSearchItem = {
  id: "00000000-0000-4000-8000-000000000001",
  createdAt: 0,
  request: "Something for my desk",
  category: null,
  topProduct: null,
};

describe("matchesFilter without a category", () => {
  it("matches the request", () => {
    expect(matchesFilter(uncategorised, "desk")).toBe(true);
  });

  it("matches no kind, since there is none", () => {
    expect(matchesFilter(uncategorised, "null")).toBe(false);
    expect(matchesFilter(uncategorised, "laptop")).toBe(false);
  });
});
