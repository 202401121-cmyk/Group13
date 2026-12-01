/** The mock saved searches' remaining cases: a cursor that isn't a page start, storage that can't be read, and "me". */
import { afterEach, describe, expect, it, vi } from "vitest";
import { createMockAccountService, MOCK_SAVED_COUNT } from "./mockService";
import { AccountError, PAGE_SIZE } from "./types";

afterEach(() => vi.restoreAllMocks());

describe("the mock account service", () => {
  it("says the fake shopper is signed in, with no name", async () => {
    expect(await createMockAccountService(0).me()).toEqual({ signedIn: true, displayName: null });
  });

  it("refuses a cursor that isn't a page start", async () => {
    const service = createMockAccountService(0);
    for (const cursor of ["abc", "-20", "1.5"]) {
      const e = await service.searches(cursor).catch((err: unknown) => err);
      expect(e).toBeInstanceOf(AccountError);
      expect((e as AccountError).kind).toBe("unknown");
    }
  });

  it("storage that can't be read is a shopper with saved searches, not the empty state", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage blocked");
    });
    const page = await createMockAccountService(0).searches(null);
    expect(page.items).toHaveLength(PAGE_SIZE);
    expect(page.nextCursor).toBe(String(PAGE_SIZE));
    expect(MOCK_SAVED_COUNT).toBeGreaterThan(PAGE_SIZE);
  });
});
