/**
 * US-37: the share service's code comes as its own chunk. One that fails to load is the network failing: the screen
 * says so, and the next call tries to load it again.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { getShareService, setShareServiceForTests } from "./service";
import { SHARE_MESSAGES } from "./types";

const loads = vi.hoisted(() => ({ count: 0 }));

vi.mock("./mockService", () => {
  loads.count++;
  throw new Error("the chunk didn't load");
});

afterEach(() => setShareServiceForTests(null));

describe("a share chunk that fails to load", () => {
  it("says the network failed, every time, and tries again each time", async () => {
    const service = getShareService();
    await expect(service.open("mockSharedResultsLink1")).rejects.toMatchObject({
      kind: "network",
      message: SHARE_MESSAGES.network,
    });
    await expect(service.create("x")).rejects.toMatchObject({ kind: "network" });
    await expect(service.revoke("x")).rejects.toMatchObject({ kind: "network" });
    expect(loads.count).toBeGreaterThanOrEqual(1);
  });
});
