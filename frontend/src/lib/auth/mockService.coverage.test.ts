/**
 * The mock sign-in's remaining cases: a session that can't be read is no session, start() reads it only once, a
 * refreshed token follows the session, a dropped session is a guest, and with no loader the browser loads the page.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { memoryStorage } from "@/test/helpers/fakeAuth";
import { createMockAuthService, MOCK_SESSION_KEY, MOCK_SESSION_MS, MOCK_USER } from "./mockService";

const NOW = Date.parse("2026-12-01T10:00:00Z");

function withSession(storage: Storage, expiresAt = NOW + MOCK_SESSION_MS) {
  storage.setItem(MOCK_SESSION_KEY, JSON.stringify({ expiresAt }));
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("the mock sign-in", () => {
  it("a session that can't be read is none: a guest with no token", async () => {
    const storage = memoryStorage();
    withSession(storage);
    storage.getItem = () => {
      throw new Error("storage blocked");
    };
    const auth = createMockAuthService({ storage, now: () => NOW, load: vi.fn(), win: window });
    auth.start();
    expect(auth.current()).toEqual({ status: "guest", error: undefined });
    expect(await auth.accessToken()).toBeNull();
  });

  it("reads the session only on the first start()", () => {
    const storage = memoryStorage();
    const auth = createMockAuthService({ storage, now: () => NOW, load: vi.fn(), win: window });
    auth.start();
    withSession(storage); // signed in elsewhere after this page read it
    auth.start();
    expect(auth.current()).toEqual({ status: "guest", error: undefined });
  });

  it("a refreshed token is the session's while it lasts, then none", async () => {
    const storage = memoryStorage();
    let now = NOW;
    withSession(storage);
    const auth = createMockAuthService({ storage, now: () => now, load: vi.fn(), win: window });
    expect(await auth.refreshedToken()).toBe("mock-access-token");
    now = NOW + MOCK_SESSION_MS; // expired
    expect(await auth.refreshedToken()).toBeNull();
    expect(storage.getItem(MOCK_SESSION_KEY)).toBeNull();
  });

  it("a dropped session is a guest, with the session gone from the tab", async () => {
    const storage = memoryStorage();
    withSession(storage);
    const auth = createMockAuthService({ storage, now: () => NOW, load: vi.fn(), win: window });
    auth.start();
    expect(auth.current()).toEqual({ status: "signedIn", user: MOCK_USER });
    await auth.dropSession();
    expect(auth.current()).toEqual({ status: "guest" });
    expect(storage.getItem(MOCK_SESSION_KEY)).toBeNull();
    expect(await auth.accessToken()).toBeNull();
  });

  it("with no loader given, a sign-in asks the browser itself to load the page to come back to", async () => {
    const storage = memoryStorage();
    const auth = createMockAuthService({ storage, now: () => NOW, win: window });
    // jsdom can't load pages, so the browser's own location is swapped for one that records what it was asked.
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    await auth.signIn("/account");
    expect(assign).toHaveBeenCalledWith("/account");
    expect(assign).toHaveBeenCalledTimes(1);
    expect(auth.current()).toEqual({ status: "signedIn", user: MOCK_USER });
  });
});
