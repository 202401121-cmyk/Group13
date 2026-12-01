/** The progress screen's live-region sentence for a stage it has no words for. */
import { describe, expect, it } from "vitest";
import { announcementFor } from "./progress";

describe("announcementFor", () => {
  it("names a stage it doesn't know by its key in words", () => {
    expect(
      announcementFor([
        { id: 1, stage: "price_check", status: "started", message: "Looking", sources: {} },
      ]),
    ).toBe("Price check: running.");
  });
});
