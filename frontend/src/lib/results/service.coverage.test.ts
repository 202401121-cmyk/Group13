/**
 * The research service's entry point (US-12, S4-10): mock by default, the live adapter fetched as its own chunk in
 * live mode, a chunk that fails to load reported as the network failing and tried again, and "Where this comes from"
 * never failing. The live adapter, the fetch stream and the sign-in state are faked: no backend, no network.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  ClaimView,
  FollowHandlers,
  ResearchInput,
  ResearchService,
  RunSnapshot,
} from "./types";

const fake = vi.hoisted(() => ({
  failChunk: false,
  signedIn: false,
  service: null as ResearchService | null,
  options: null as { baseUrl: string; openStream: (url: string) => unknown } | null,
  streams: [] as { url: string; bearer: unknown }[],
}));

// Registered again before each import (vi.doMock), so a test can make the chunk fail to load and then load.
const adapterModule = () => {
  if (fake.failChunk) throw new Error("the chunk didn't load");
  return {
    createLiveResearchService: (_client: unknown, options: typeof fake.options) => {
      fake.options = options;
      return fake.service;
    },
  };
};

vi.mock("./fetchStream", () => ({
  FetchEventStream: class {
    constructor(url: string, bearer: unknown) {
      fake.streams.push({ url, bearer });
    }
  },
}));

vi.mock("@/lib/auth/service", () => ({
  bearerSource: { token: () => null, refreshed: () => Promise.resolve(null) },
  maySendToken: () => fake.signedIn,
}));

const INPUT: ResearchInput = {
  sessionId: `sess_${"a".repeat(24)}`,
  category: "laptop",
  rubric: [],
  mustHaves: [],
  exclusions: [],
};
const CLAIMS: ClaimView[] = [
  {
    claimId: "c1",
    side: "supporting",
    quote: "Lasts all day.",
    quoteWithheld: null,
    source: {
      id: "s1",
      name: "example.com",
      typeLabel: "Review site",
      url: "https://example.com",
      dateLabel: null,
    },
  },
];

function liveService(over: Partial<ResearchService> = {}): ResearchService {
  return {
    isMock: false,
    start: vi.fn(() => Promise.resolve("srch_1")),
    read: vi.fn(() =>
      Promise.resolve<RunSnapshot>({
        searchId: "srch_1",
        status: "running",
        startedAt: 0,
        events: [],
        result: null,
      }),
    ),
    follow: vi.fn(() => vi.fn()),
    cancel: vi.fn(() => Promise.resolve("stopping" as const)),
    evidence: vi.fn(() =>
      Promise.resolve({
        state: "verified" as const,
        claims: [],
        withheldReason: null,
        from: "route" as const,
      }),
    ),
    ...over,
  };
}

const handlers = (): FollowHandlers => ({ onEvent: vi.fn(), onEnd: vi.fn(), onError: vi.fn() });

async function load(mode: "live" | "mock") {
  vi.resetModules();
  vi.doMock("./liveAdapter", adapterModule);
  vi.stubEnv("VITE_API_MODE", mode);
  vi.stubEnv("VITE_API_BASE_URL", "http://api.test/");
  return (await import("./service")).getResearchService();
}

beforeEach(() => {
  fake.failChunk = false;
  fake.signedIn = false;
  fake.service = liveService();
  fake.options = null;
  fake.streams = [];
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("getResearchService", () => {
  it("gives the mock service when the mode isn't live, and the same one every time", async () => {
    vi.resetModules();
    vi.stubEnv("VITE_API_MODE", "mock");
    const { getResearchService } = await import("./service");
    const first = getResearchService();
    expect(first.isMock).toBe(true);
    expect(getResearchService()).toBe(first);
    expect(fake.options).toBeNull(); // the live chunk was never asked for
  });

  it("passes each call to the live adapter, made with the base URL", async () => {
    const service = await load("live");
    expect(service.isMock).toBe(false);
    await expect(service.start(INPUT)).resolves.toBe("srch_1");
    await expect(service.read("srch_1", INPUT)).resolves.toMatchObject({ searchId: "srch_1" });
    await expect(service.cancel("srch_1")).resolves.toBe("stopping");
    await expect(service.evidence("srch_1", "p1", "battery", CLAIMS)).resolves.toMatchObject({
      from: "route",
    });
    expect(fake.options?.baseUrl).toBe("http://api.test");
    expect(fake.service!.start).toHaveBeenCalledWith(INPUT);
    expect(fake.service!.cancel).toHaveBeenCalledWith("srch_1");
  });

  it("reads a signed-in shopper's stream with fetch, and a guest's with EventSource", async () => {
    const opened: string[] = [];
    vi.stubGlobal(
      "EventSource",
      class {
        constructor(url: string) {
          opened.push(url);
        }
      },
    );
    await (await load("live")).start(INPUT);
    fake.signedIn = true;
    fake.options!.openStream("http://api.test/runs/1/events");
    expect(fake.streams.map((s) => s.url)).toEqual(["http://api.test/runs/1/events"]);
    expect(opened).toEqual([]);
    fake.signedIn = false;
    fake.options!.openStream("http://api.test/runs/2/events");
    expect(opened).toEqual(["http://api.test/runs/2/events"]);
    expect(fake.streams).toHaveLength(1);
  });

  it("follows the run once the adapter is there, and stops following when asked", async () => {
    const stop = vi.fn();
    fake.service = liveService({ follow: vi.fn(() => stop) });
    const service = await load("live");
    const h = handlers();
    const close = service.follow("srch_1", INPUT, h);
    await service.read("srch_1", INPUT); // settles after the follow's own wait on the same adapter
    expect(fake.service.follow).toHaveBeenCalledWith("srch_1", INPUT, h);
    close();
    expect(stop).toHaveBeenCalledTimes(1);
  });

  it("never follows a run that was closed before the adapter arrived", async () => {
    const service = await load("live");
    const close = service.follow("srch_1", INPUT, handlers());
    close();
    await service.read("srch_1", INPUT);
    expect(fake.service!.follow).not.toHaveBeenCalled();
  });

  it("says the network failed when the chunk doesn't load, then tries the chunk again", async () => {
    fake.failChunk = true;
    const service = await load("live");
    await expect(service.start(INPUT)).rejects.toMatchObject({
      kind: "network",
      message: "We couldn't reach ShopSense. Check your connection and try again.",
    });
    fake.failChunk = false;
    vi.doMock("./liveAdapter", adapterModule); // the chunk loads on the next try
    await expect(service.start(INPUT)).resolves.toBe("srch_1");
  });

  it("tells a follower the network failed when the chunk doesn't load, unless it already closed", async () => {
    fake.failChunk = true;
    const service = await load("live");
    const open = handlers();
    service.follow("srch_1", INPUT, open);
    const closed = handlers();
    service.follow("srch_1", INPUT, closed)();
    await expect(service.start(INPUT)).rejects.toMatchObject({ kind: "network" });
    expect(open.onError).toHaveBeenCalledWith(expect.objectContaining({ kind: "network" }));
    expect(closed.onError).not.toHaveBeenCalled();
  });

  it("gives back the result's own claims when the evidence can't be had", async () => {
    fake.service = liveService({ evidence: vi.fn(() => Promise.reject(new Error("offline"))) });
    const service = await load("live");
    await expect(service.evidence("srch_1", "p1", "battery", CLAIMS)).resolves.toEqual({
      state: null,
      claims: CLAIMS,
      withheldReason: null,
      from: "citations",
    });
  });
});
