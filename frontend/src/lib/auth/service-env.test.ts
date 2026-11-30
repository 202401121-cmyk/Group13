import { afterEach, describe, expect, it, vi } from "vitest";
import type { AuthService } from "./types";

const created = vi.hoisted(() => [] as { url: string; publishableKey: string }[]);

vi.mock("./liveService", () => ({
  createLiveAuthService: (options: { url: string; publishableKey: string }): AuthService => {
    created.push(options);
    const state = { status: "guest" } as const;
    return {
      isMock: false,
      current: () => state,
      subscribe: () => () => undefined,
      start: () => undefined,
      signIn: async () => undefined,
      signOut: async () => undefined,
      accessToken: async () => null,
      refreshedToken: async () => null,
      dropSession: async () => undefined,
    };
  },
}));

const { getAuthService, setAuthServiceForTests } = await import("./service");
const PROJECT = "https://abcdefghij.supabase.co"; // made up for this test

afterEach(() => {
  vi.unstubAllEnvs();
  setAuthServiceForTests(null);
  created.length = 0;
});

describe("the live sign-in service, from the deployed settings", () => {
  it("is given the project address when VITE_SUPABASE_URL holds Supabase's callback address, as staging's did", async () => {
    vi.stubEnv("VITE_API_MODE", "live");
    vi.stubEnv("VITE_SUPABASE_URL", `${PROJECT}/auth/v1/callback`);
    vi.stubEnv("VITE_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_made_up");
    setAuthServiceForTests(null);
    const auth = getAuthService();
    auth.start();
    await vi.waitFor(() => expect(created).toHaveLength(1));
    expect(created[0]).toEqual({ url: PROJECT, publishableKey: "sb_publishable_made_up" });
    expect(getAuthService()).toBe(auth); // one service for the page
  });

  it("has no sign-in when VITE_SUPABASE_URL is not set", () => {
    vi.stubEnv("VITE_API_MODE", "live");
    vi.stubEnv("VITE_SUPABASE_URL", undefined);
    vi.stubEnv("VITE_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_made_up");
    setAuthServiceForTests(null);
    expect(getAuthService().current()).toEqual({ status: "unavailable" });
    expect(created).toHaveLength(0);
  });
});
