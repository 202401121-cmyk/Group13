/**
 * Live sign-in's remaining cases: supabase-js itself is set up for PKCE with a kept, refreshed session; a client that
 * can't be made is a guest; a token that can't be read is none; and a sign-in code already gone from the address is
 * no failed sign-in.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeSupabase, session } from "@/test/helpers/fakeAuth";
import { createLiveAuthService, ENDED_KEY, supabaseAuthClient } from "./liveService";
import { SESSION_ENDED } from "./types";

const supabase = vi.hoisted(() => ({
  created: [] as { url: string; key: string; options: unknown }[],
  auth: null as unknown,
}));

vi.mock("@supabase/supabase-js", () => ({
  createClient: (url: string, key: string, options: unknown) => {
    supabase.created.push({ url, key, options });
    return { auth: supabase.auth };
  },
}));

const URL_ = "https://testproject.supabase.test";
const KEY = "sb_publishable_test";
const settled = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
  supabase.created.length = 0;
  supabase.auth = null;
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("supabaseAuthClient", () => {
  it("makes supabase-js's client with the publishable key, PKCE, a kept session and auto refresh, and gives its auth", async () => {
    const auth = { marker: "auth client" };
    supabase.auth = auth;
    expect(await supabaseAuthClient(URL_, KEY)).toBe(auth);
    expect(supabase.created).toEqual([
      {
        url: URL_,
        key: KEY,
        options: {
          auth: {
            flowType: "pkce",
            persistSession: true,
            autoRefreshToken: true,
            detectSessionInUrl: true,
          },
        },
      },
    ]);
  });

  it("is what the live service uses when no client is given", async () => {
    const fake = fakeSupabase(session("u9"));
    supabase.auth = fake.auth;
    const auth = createLiveAuthService({ url: URL_, publishableKey: KEY, load: vi.fn() });
    auth.start();
    await vi.waitFor(() => expect(auth.current().status).not.toBe("loading"));
    expect(supabase.created).toHaveLength(1);
    expect(auth.current()).toMatchObject({ status: "signedIn", user: { id: "u9" } });
  });
});

describe("the live service", () => {
  it("a client that can't be made is a guest, saying why the last session ended, and has no token", async () => {
    sessionStorage.setItem(ENDED_KEY, "1");
    const auth = createLiveAuthService({
      url: URL_,
      publishableKey: KEY,
      makeClient: () => Promise.reject(new Error("supabase-js failed to load")),
      load: vi.fn(),
    });
    auth.start();
    await settled();
    expect(auth.current()).toEqual({ status: "guest", error: SESSION_ENDED });
    expect(await auth.accessToken()).toBeNull(); // ready: never SignInNotReady
  });

  it("storage that can't be read is a guest with nothing to say", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage blocked");
    });
    const fake = fakeSupabase(null);
    const auth = createLiveAuthService({
      url: URL_,
      publishableKey: KEY,
      makeClient: async () => fake.auth,
      load: vi.fn(),
    });
    auth.start();
    await settled();
    expect(auth.current()).toEqual({ status: "guest", error: undefined });
  });

  it("a sign-in code already gone from the address by the time the session is read is no failed sign-in", async () => {
    window.history.replaceState(null, "", "/account?code=abc");
    const fake = fakeSupabase(null);
    let readSession!: () => void;
    const gate = new Promise<void>((resolve) => (readSession = resolve));
    const getSession = fake.auth.getSession;
    fake.auth.getSession = async () => {
      await gate;
      return getSession();
    };
    const auth = createLiveAuthService({
      url: URL_,
      publishableKey: KEY,
      makeClient: async () => fake.auth,
      load: vi.fn(),
    });
    auth.start();
    window.history.replaceState(null, "", "/account"); // supabase-js took the code out meanwhile
    readSession();
    await settled();
    expect(auth.current()).toEqual({ status: "guest", error: undefined });
    expect(window.location.pathname + window.location.search).toBe("/account");
  });

  it("a signed-in shopper's account date that can't be read is unknown", async () => {
    const s = session("u2");
    const fake = fakeSupabase({ ...s, user: { ...s.user, created_at: "not a date" } });
    const auth = createLiveAuthService({
      url: URL_,
      publishableKey: KEY,
      makeClient: async () => fake.auth,
      load: vi.fn(),
    });
    auth.start();
    await settled();
    expect(auth.current()).toMatchObject({ status: "signedIn", user: { id: "u2", since: null } });
  });

  it("a refresh that gives no session, or fails outright, is no token", async () => {
    const fake = fakeSupabase(session("u3"));
    const auth = createLiveAuthService({
      url: URL_,
      publishableKey: KEY,
      makeClient: async () => fake.auth,
      load: vi.fn(),
    });
    auth.start();
    await settled();
    fake.errors.refresh = new Error("refresh token revoked");
    expect(await auth.refreshedToken()).toBeNull();
    fake.auth.refreshSession = () => Promise.reject(new Error("network down"));
    expect(await auth.refreshedToken()).toBeNull();
    expect(await auth.accessToken()).toBe("token-for-u3"); // the kept session still answers
  });

  it("with no page loader given, a sign-out asks the browser itself to load the page", async () => {
    const fake = fakeSupabase(session("u4"));
    const auth = createLiveAuthService({
      url: URL_,
      publishableKey: KEY,
      makeClient: async () => fake.auth,
    });
    auth.start();
    await settled();
    // jsdom can't load pages, so the browser's own location is swapped for one that records what it was asked.
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    await auth.signOut("/privacy");
    expect(auth.current()).toEqual({ status: "guest" });
    expect(assign).toHaveBeenCalledWith("/privacy");
    expect(assign).toHaveBeenCalledTimes(1);
  });
});
