/**
 * The sign-in service's shell: a service loaded on first use passes every call to the real one and tells its
 * listeners; live mode with no sign-in does nothing; mock mode is the mock; and the API client's token source reads
 * the page's service at the moment of each call.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { memoryStorage } from "@/test/helpers/fakeAuth";
import { createMockAuthService, MOCK_USER } from "./mockService";
import {
  bearerSource,
  deferredAuthService,
  getAuthService,
  setAuthServiceForTests,
  unavailableAuthService,
} from "./service";
import type { AuthService, AuthState } from "./types";

beforeEach(() => {
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});
afterEach(() => {
  vi.unstubAllEnvs();
  setAuthServiceForTests(null);
});

/** The mock service on a storage of its own, with a spy for the page loads. */
function mockService() {
  const load = vi.fn();
  const storage = memoryStorage();
  return { real: createMockAuthService({ storage, load, win: window }), load, storage };
}

describe("a service loaded on first use", () => {
  it("tells its listeners each state, and stops telling one that unsubscribed", async () => {
    const { real } = mockService();
    const auth = deferredAuthService(true, async () => real);
    const seen: AuthState[] = [];
    const gone: AuthState[] = [];
    auth.subscribe((s) => seen.push(s));
    const stop = auth.subscribe((s) => gone.push(s));
    stop();
    auth.start();
    await vi.waitFor(() => expect(auth.current().status).toBe("guest"));
    expect(seen.at(-1)).toEqual({ status: "guest", error: undefined });
    expect(gone).toEqual([]);
  });

  it("passes sign-in, tokens, sign-out and a dropped session to the real service", async () => {
    const { real, load } = mockService();
    const auth = deferredAuthService(true, async () => real);
    auth.start();
    await vi.waitFor(() => expect(auth.current().status).toBe("guest"));
    expect(await auth.refreshedToken()).toBeNull();

    await auth.signIn("/account");
    expect(load).toHaveBeenLastCalledWith("/account");
    expect(auth.current()).toEqual({ status: "signedIn", user: MOCK_USER });
    expect(await auth.accessToken()).toBe("mock-access-token");
    expect(await auth.refreshedToken()).toBe("mock-access-token");

    await auth.dropSession();
    expect(auth.current()).toEqual({ status: "guest" });
    expect(await auth.accessToken()).toBeNull();

    await auth.signIn("/");
    await auth.signOut("/privacy");
    expect(load).toHaveBeenLastCalledWith("/privacy");
    expect(auth.current()).toEqual({ status: "guest" });
  });

  it("whose code can't be had: sign-out, a refresh and a dropped session do nothing and never throw", async () => {
    const auth = deferredAuthService(false, () => Promise.reject(new Error("chunk")));
    await expect(auth.signOut("/")).resolves.toBeUndefined();
    await expect(auth.refreshedToken()).resolves.toBeNull();
    await expect(auth.dropSession()).resolves.toBeUndefined();
    expect(auth.current()).toEqual({ status: "guest" });
  });
});

describe("live mode with no sign-in", () => {
  it("every call does nothing: no sign-in, no sign-out, no token", async () => {
    const auth = unavailableAuthService();
    const told = vi.fn();
    auth.subscribe(told)();
    await expect(auth.signIn("/")).resolves.toBeUndefined();
    await expect(auth.signOut("/")).resolves.toBeUndefined();
    await expect(auth.refreshedToken()).resolves.toBeNull();
    await expect(auth.dropSession()).resolves.toBeUndefined();
    expect(auth.current()).toEqual({ status: "unavailable" });
    expect(told).not.toHaveBeenCalled();
  });
});

describe("getAuthService", () => {
  it("is the mock in mock mode, and one for the page", () => {
    vi.stubEnv("VITE_API_MODE", "mock");
    const auth = getAuthService();
    expect(auth.isMock).toBe(true);
    expect(auth.current()).toEqual({ status: "loading" });
    expect(getAuthService()).toBe(auth);
  });

  it("has no sign-in in live mode when the publishable key is not set", () => {
    vi.stubEnv("VITE_API_MODE", "live");
    vi.stubEnv("VITE_SUPABASE_URL", "https://abcdefghij.supabase.co");
    vi.stubEnv("VITE_SUPABASE_PUBLISHABLE_KEY", undefined);
    expect(getAuthService().current()).toEqual({ status: "unavailable" });
  });
});

describe("bearerSource", () => {
  it("reads the token, and a refreshed one, from the page's service at the moment of the call", async () => {
    const asked: string[] = [];
    const fake: AuthService = {
      ...unavailableAuthService(),
      accessToken: async () => {
        asked.push("token");
        return "t-now";
      },
      refreshedToken: async () => {
        asked.push("refreshed");
        return "t-fresh";
      },
    };
    setAuthServiceForTests(fake);
    expect(await bearerSource.token()).toBe("t-now");
    expect(await bearerSource.refreshed()).toBe("t-fresh");
    expect(asked).toEqual(["token", "refreshed"]);
    setAuthServiceForTests(unavailableAuthService());
    expect(await bearerSource.token()).toBeNull();
  });
});
