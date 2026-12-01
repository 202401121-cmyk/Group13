/**
 * The account service's shell: mock or live by VITE_API_MODE, its adapter fetched on first use, and a chunk that fails
 * to load is the network failing, with the next call trying again.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setAuthServiceForTests, unavailableAuthService } from "@/lib/auth/service";
import type { AuthService } from "@/lib/auth/types";
import { getAccountService, setAccountServiceForTests } from "./service";
import { AccountError } from "./types";

const loads = vi.hoisted(() => ({ failNext: 0, made: 0 }));

vi.mock("./mockService", async (importOriginal) => {
  const real = await importOriginal<typeof import("./mockService")>();
  return {
    ...real,
    createMockAccountService: () => {
      if (loads.failNext > 0) {
        loads.failNext -= 1;
        throw new Error("the chunk failed to load");
      }
      loads.made += 1;
      return real.createMockAccountService(0);
    },
  };
});

const signedIn = (token: string): AuthService => ({
  ...unavailableAuthService(),
  accessToken: async () => token,
});

beforeEach(() => {
  loads.failNext = 0;
  loads.made = 0;
  setAccountServiceForTests(null);
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  setAccountServiceForTests(null);
  setAuthServiceForTests(null);
});

describe("getAccountService", () => {
  it("is the mock by default, one for the page, and loads its adapter only when first used", async () => {
    vi.stubEnv("VITE_API_MODE", "mock");
    const service = getAccountService();
    expect(service.isMock).toBe(true);
    expect(getAccountService()).toBe(service);
    expect(loads.made).toBe(0);
    expect(await service.me()).toEqual({ signedIn: true, displayName: null });
    const page = await service.searches(null);
    expect(page.items.length).toBeGreaterThan(0);
    const one = await service.search(page.items[0]!.id);
    expect(one.request).toBe(page.items[0]!.request);
    expect(loads.made).toBe(1); // loaded once, kept for every later call
  });

  it("a chunk that fails to load is the network, and the next call loads it again", async () => {
    vi.stubEnv("VITE_API_MODE", "mock");
    loads.failNext = 1;
    const service = getAccountService();
    const e = await service.me().catch((err: unknown) => err);
    expect(e).toBeInstanceOf(AccountError);
    expect((e as AccountError).kind).toBe("network");
    expect(await service.me()).toEqual({ signedIn: true, displayName: null });
    expect(loads.made).toBe(1);
  });

  it("live: calls the backend at VITE_API_BASE_URL with the shopper's token", async () => {
    vi.stubEnv("VITE_API_MODE", "live");
    vi.stubEnv("VITE_API_BASE_URL", "http://backend.test/");
    setAuthServiceForTests(signedIn("tok-1"));
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ signed_in: true, user_id: null, display_name: "Asha" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const service = getAccountService();
    expect(service.isMock).toBe(false);
    expect(await service.me()).toEqual({ signedIn: true, displayName: "Asha" });
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://backend.test/api/me");
    expect((init.headers as Record<string, string>)["Authorization"]).toBe("Bearer tok-1");
    expect(loads.made).toBe(0); // live mode never builds the mock
  });
});
