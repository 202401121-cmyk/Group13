/**
 * The memory service's shell (US-11): mock or live by VITE_API_MODE, its adapter fetched on first use, a chunk that
 * fails to load is the network, and a held forget waits for the adapter when it isn't loaded yet.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setAuthServiceForTests, unavailableAuthService } from "@/lib/auth/service";
import type { AuthService } from "@/lib/auth/types";
import { MemoryError, type MemoryService } from "./memory";
import { getMemoryService, setMemoryServiceForTests } from "./memoryService";

const loads = vi.hoisted(() => ({
  failNext: 0,
  made: 0,
  fake: null as null | (() => MemoryService),
}));

vi.mock("./memoryMock", async (importOriginal) => {
  const real = await importOriginal<typeof import("./memoryMock")>();
  return {
    ...real,
    createMockMemoryService: () => {
      if (loads.failNext > 0) {
        loads.failNext -= 1;
        throw new Error("the chunk failed to load");
      }
      loads.made += 1;
      return loads.fake ? loads.fake() : real.createMockMemoryService(0);
    },
  };
});

/** A memory service that records what was asked of it. */
function recorder() {
  const asked: string[] = [];
  const service: MemoryService = {
    isMock: true,
    list: async () => {
      asked.push("list");
      return [];
    },
    edit: async (id) => {
      asked.push(`edit ${id}`);
      throw new MemoryError("changed");
    },
    forget: async (id) => void asked.push(`forget ${id}`),
    holdForget: (id) => ({
      send: async () => void asked.push(`send ${id}`),
      sendAsPageGoes: () => void asked.push(`page-goes ${id}`),
    }),
    forgetAll: async () => void asked.push("forgetAll"),
    download: async () => {
      asked.push("download");
      return { name: "f.json", text: "{}\n" };
    },
    deleteAccount: async (typed) => void asked.push(`delete ${typed}`),
  };
  return { service, asked };
}

beforeEach(() => {
  loads.failNext = 0;
  loads.made = 0;
  loads.fake = null;
  setMemoryServiceForTests(null);
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  setMemoryServiceForTests(null);
  setAuthServiceForTests(null);
});

describe("getMemoryService", () => {
  it("is the mock by default, one for the page, passing each call to the adapter", async () => {
    vi.stubEnv("VITE_API_MODE", "mock");
    const { service: fake, asked } = recorder();
    loads.fake = () => fake;
    const service = getMemoryService();
    expect(service.isMock).toBe(true);
    expect(getMemoryService()).toBe(service);
    expect(loads.made).toBe(0);
    expect(await service.list()).toEqual([]);
    await expect(service.edit("id-1", { weight: 2 })).rejects.toMatchObject({ kind: "changed" });
    await service.forget("id-2");
    await service.forgetAll();
    expect(await service.download()).toEqual({ name: "f.json", text: "{}\n" });
    await service.deleteAccount("delete");
    expect(asked).toEqual([
      "list",
      "edit id-1",
      "forget id-2",
      "forgetAll",
      "download",
      "delete delete",
    ]);
    expect(loads.made).toBe(1);
  });

  it("the real mock adapter answers through the shell", async () => {
    vi.stubEnv("VITE_API_MODE", "mock");
    const items = await getMemoryService().list();
    expect(items.length).toBeGreaterThan(0);
  });

  it("a held forget passes send and page-goes to the adapter's own hold, once it is ready", async () => {
    vi.stubEnv("VITE_API_MODE", "mock");
    const { service: fake, asked } = recorder();
    loads.fake = () => fake;
    const service = getMemoryService();
    await service.list(); // the adapter is loaded
    const held = service.holdForget("id-3");
    await held.send(); // the adapter's hold is ready once a send has come through it
    expect(asked).toEqual(["list", "send id-3"]);
    held.sendAsPageGoes(); // ready: sent at once, with nothing awaited
    expect(asked).toEqual(["list", "send id-3", "page-goes id-3"]);
  });

  it("a held forget closed before the adapter has loaded is sent as soon as it has", async () => {
    vi.stubEnv("VITE_API_MODE", "mock");
    const { service: fake, asked } = recorder();
    loads.fake = () => fake;
    const held = getMemoryService().holdForget("id-4");
    held.sendAsPageGoes(); // nothing loaded yet
    expect(asked).toEqual([]);
    await vi.waitFor(() => expect(asked).toEqual(["page-goes id-4"]));
  });

  it("a chunk that fails to load is the network for every call, a hold's send too, and the next call loads it again", async () => {
    vi.stubEnv("VITE_API_MODE", "mock");
    const { service: fake, asked } = recorder();
    loads.fake = () => fake;
    loads.failNext = 1;
    const service = getMemoryService();
    const held = service.holdForget("id-5");
    held.sendAsPageGoes(); // swallowed: the page is going
    await expect(held.send()).rejects.toMatchObject({ kind: "network" });
    expect(asked).toEqual([]);
    expect(await service.list()).toEqual([]);
    expect(asked).toEqual(["list"]);
  });

  it("live: lists from the backend at VITE_API_BASE_URL with the shopper's token", async () => {
    vi.stubEnv("VITE_API_MODE", "live");
    vi.stubEnv("VITE_API_BASE_URL", "http://backend.test");
    const auth: AuthService = { ...unavailableAuthService(), accessToken: async () => "tok-2" };
    setAuthServiceForTests(auth);
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ items: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const service = getMemoryService();
    expect(service.isMock).toBe(false);
    expect(await service.list()).toEqual([]);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://backend.test/api/me/preferences");
    expect((init.headers as Record<string, string>)["Authorization"]).toBe("Bearer tok-2");
    expect(loads.made).toBe(0);
  });
});
