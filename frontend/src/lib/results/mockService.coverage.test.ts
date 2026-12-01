/**
 * The mock research service (US-12): each scenario's timed script, followed and read on fake time, stops, a reload
 * picking a run up from this tab's storage, and storage that is blocked or gone. No backend and no real waiting.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createMockResearchService } from "./mockService";
import type {
  FollowHandlers,
  ProgressEvent,
  ResearchInput,
  ResearchService,
  RunSnapshot,
} from "./types";

const STAGE_MS = 750;
const END_MS = 8 * STAGE_MS + 500; // a whole run: 8 stages, then the result

let sessions = 0;
let sessionId: string;

const input = (scenario?: string): ResearchInput => ({
  sessionId,
  category: "laptop",
  rubric: [{ criterionId: "cpu", title: "CPU speed", weight: 8 }],
  mustHaves: [],
  exclusions: [],
  scenario,
});

interface Seen {
  events: ProgressEvent[];
  ends: RunSnapshot[];
  errors: unknown[];
  handlers: FollowHandlers;
}

function watcher(): Seen {
  const seen: Seen = {
    events: [],
    ends: [],
    errors: [],
    handlers: {
      onEvent: (e) => seen.events.push(e),
      onEnd: (r) => seen.ends.push(r),
      onError: (e) => seen.errors.push(e),
    },
  };
  return seen;
}

const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms);

async function begin(service: ResearchService, scenario?: string): Promise<string> {
  const started = service.start(input(scenario));
  await wait(300);
  await vi.dynamicImportSettled(); // the result fixtures, fetched when a search starts
  return started;
}

async function read(
  service: ResearchService,
  searchId: string,
  scenario?: string,
): Promise<RunSnapshot> {
  const answer = service.read(searchId, input(scenario));
  await wait(300);
  return answer;
}

beforeEach(() => {
  vi.useFakeTimers();
  sessions += 1;
  sessionId = `sess_mockservicecov${sessions}`;
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  sessionStorage.clear();
});

describe("a whole run", () => {
  it("starts with a search ID, sends every stage in order, then ends with the mock result", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service); // no scenario: the plain success
    expect(searchId).toMatch(/^srch_[0-9a-f]{24}$/);
    const seen = watcher();
    service.follow(searchId, input(), seen.handlers);
    await wait(END_MS);
    expect(seen.events.map((e) => e.id)).toEqual(Array.from({ length: 16 }, (_, i) => i + 1));
    expect(seen.events.find((e) => e.stage === "enrich" && e.status !== "started")?.status).toBe(
      "fallback",
    );
    expect(seen.ends).toHaveLength(1);
    expect(seen.ends[0]).toMatchObject({
      searchId,
      status: "done",
      result: { source: "mock", searchId },
    });
    expect(seen.errors).toEqual([]);
  });

  it("follows a run that has already ended with its end at once", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service);
    await wait(END_MS);
    const seen = watcher();
    service.follow(searchId, input(), seen.handlers);
    expect(seen.events).toHaveLength(16);
    expect(seen.ends.map((r) => r.status)).toEqual(["done"]);
  });

  it("sends nothing more once the follower closes", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service);
    const seen = watcher();
    const close = service.follow(searchId, input(), seen.handlers);
    await wait(STAGE_MS);
    close();
    await wait(END_MS);
    expect(seen.events.map((e) => e.id)).toEqual([1, 2, 3]);
    expect(seen.ends).toEqual([]);
  });
});

describe("scenarios", () => {
  it("busy: the start is refused", async () => {
    const service = createMockResearchService();
    const started = service.start(input("busy"));
    const check = expect(started).rejects.toMatchObject({ kind: "busy" });
    await wait(300);
    await check;
  });

  it("llm-unavailable: the first search has the outage, a retry works, and the next has it again", async () => {
    const service = createMockResearchService();
    const outage = async () => {
      const searchId = await begin(service, "llm-unavailable");
      await wait(END_MS);
      return (await read(service, searchId)).result?.llmUnavailable ?? false;
    };
    expect(await outage()).toBe(true);
    expect(await outage()).toBe(false);
    expect(await outage()).toBe(true);
  });

  it("timeout: two stages, then nothing more, and the run never ends", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service, "timeout");
    const seen = watcher();
    service.follow(searchId, input(), seen.handlers);
    await wait(10 * END_MS);
    expect(seen.events.map((e) => `${e.stage}:${e.status}`)).toEqual([
      "research:started",
      "research:done",
      "extract:started",
      "extract:done",
      "match:started",
    ]);
    expect(seen.ends).toEqual([]);
    expect((await read(service, searchId)).status).toBe("running");
  });

  it("network-retry: the stream fails once, and following again reads the whole run", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service, "network-retry");
    const first = watcher();
    service.follow(searchId, input(), first.handlers);
    await wait(2 * STAGE_MS);
    expect(first.errors).toEqual([expect.objectContaining({ kind: "network" })]);
    const second = watcher();
    service.follow(searchId, input(), second.handlers);
    await wait(END_MS);
    expect(second.errors).toEqual([]);
    expect(second.ends.map((r) => r.status)).toEqual(["done"]);
    expect(second.events).toHaveLength(16);
  });

  it("invalid-event: the stream fails each time it is followed", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service, "invalid-event");
    for (let i = 0; i < 2; i += 1) {
      const seen = watcher();
      service.follow(searchId, input(), seen.handlers);
      await wait(2 * STAGE_MS);
      expect(seen.errors).toEqual([
        expect.objectContaining({
          kind: "unknown",
          message: expect.stringMatching(/couldn't read/),
        }),
      ]);
    }
  });

  it("stage-failed: the price step fails, and the result is partial", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service, "stage-failed");
    const seen = watcher();
    service.follow(searchId, input(), seen.handlers);
    await wait(END_MS);
    expect(seen.events.at(-1)).toMatchObject({ stage: "commerce", status: "failed" });
    expect(seen.ends[0]).toMatchObject({ status: "done", result: { partial: true } });
  });

  it("run-failed: three stages, then the run fails", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service, "run-failed");
    const seen = watcher();
    service.follow(searchId, input(), seen.handlers);
    await wait(3 * STAGE_MS + 500);
    expect(seen.ends.map((r) => [r.status, r.result])).toEqual([["failed", null]]);
    expect((await read(service, searchId)).status).toBe("failed");
  });

  it("connection-lost: the stream goes quiet, and only reading the run shows its end", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service, "connection-lost");
    const seen = watcher();
    service.follow(searchId, input(), seen.handlers);
    await wait(END_MS);
    expect(seen.events).toHaveLength(5);
    expect(seen.ends).toEqual([]);
    expect((await read(service, searchId)).status).toBe("done");
  });

  it("connection-lost: following again after the quiet sends only what came before it", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service, "connection-lost");
    await wait(4 * STAGE_MS);
    const seen = watcher();
    service.follow(searchId, input(), seen.handlers);
    await wait(END_MS);
    expect(seen.events.map((e) => e.id)).toEqual([1, 2, 3, 4, 5]);
    expect(seen.ends).toEqual([]);
  });
});

describe("stopping", () => {
  it("a stop lands after a moment: the stream ends cancelled, and a second stop says it already has", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service);
    const seen = watcher();
    service.follow(searchId, input(), seen.handlers);
    await wait(STAGE_MS);
    await expect(service.cancel(searchId)).resolves.toBe("stopping");
    expect((await read(service, searchId)).status).toBe("running"); // read 300 ms in: not landed yet
    await wait(100);
    expect(seen.ends.map((r) => r.status)).toEqual(["cancelled"]);
    expect(seen.ends[0]!.events.map((e) => e.id)).toEqual([1, 2, 3]);
    expect((await read(service, searchId)).status).toBe("cancelled");
    await expect(service.cancel(searchId)).resolves.toBe("stopped");
  });

  it("a stop with nobody following still lands, and a later follower sees it end", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service);
    await expect(service.cancel(searchId)).resolves.toBe("stopping");
    const seen = watcher();
    service.follow(searchId, input(), seen.handlers);
    await wait(400);
    expect(seen.ends.map((r) => r.status)).toEqual(["cancelled"]);
  });

  it("stop-too-late, and a stop after the end, say it is too late", async () => {
    const service = createMockResearchService();
    const late = await begin(service, "stop-too-late");
    await expect(service.cancel(late)).resolves.toBe("tooLate");
    const ended = await begin(service);
    await wait(END_MS);
    await expect(service.cancel(ended)).resolves.toBe("tooLate");
  });

  it("a stop after a stream went quiet brings no end on that stream", async () => {
    const service = createMockResearchService();
    const searchId = await begin(service, "connection-lost");
    const seen = watcher();
    service.follow(searchId, input(), seen.handlers);
    await wait(3 * STAGE_MS);
    await expect(service.cancel(searchId)).resolves.toBe("stopping");
    await wait(END_MS);
    expect(seen.ends).toEqual([]);
    expect((await read(service, searchId)).status).toBe("cancelled");
  });
});

describe("a search it doesn't have", () => {
  it("is not found when read, followed or stopped", async () => {
    const service = createMockResearchService();
    const missing = `srch_${"0".repeat(24)}`;
    const reading = expect(service.read(missing, input())).rejects.toMatchObject({
      kind: "notFound",
    });
    await wait(300);
    await reading;
    const seen = watcher();
    const close = service.follow(missing, input(), seen.handlers);
    expect(seen.errors).toEqual([expect.objectContaining({ kind: "notFound" })]);
    expect(() => close()).not.toThrow();
    await expect(service.cancel(missing)).rejects.toMatchObject({ kind: "notFound" });
  });

  it("is not found when this tab's storage can't be read", async () => {
    vi.resetModules();
    const fresh = (await import("./mockService")).createMockResearchService();
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    await expect(fresh.cancel(`srch_${"1".repeat(24)}`)).rejects.toMatchObject({
      kind: "notFound",
    });
  });
});

describe("after a reload", () => {
  it("picks a finished run up from this tab's storage and fetches the results to end it", async () => {
    const searchId = await begin(createMockResearchService());
    await wait(END_MS);
    vi.resetModules(); // a reload: nothing in memory, the fixtures not fetched yet
    const fresh = (await import("./mockService")).createMockResearchService();
    const seen = watcher();
    fresh.follow(searchId, input(), seen.handlers);
    expect(seen.ends).toEqual([]); // the fixtures are on their way
    await wait(0);
    await vi.dynamicImportSettled();
    expect(seen.ends.map((r) => [r.status, r.result?.source])).toEqual([["done", "mock"]]);
  });

  it("ends a stopped run as cancelled even when its storage is gone by the time it lands", async () => {
    const first = createMockResearchService();
    const searchId = await begin(first);
    await first.cancel(searchId);
    const stored = sessionStorage.getItem(`shopsense.mockRun.${searchId}`);
    expect(stored).not.toBeNull();
    vi.resetModules();
    const fresh = (await import("./mockService")).createMockResearchService();
    // Found once, then gone: cleared by another tab of the same site, say.
    vi.spyOn(Storage.prototype, "getItem").mockReturnValueOnce(stored).mockReturnValue(null);
    const seen = watcher();
    fresh.follow(searchId, input(), seen.handlers);
    await wait(400);
    await vi.dynamicImportSettled();
    expect(seen.ends.map((r) => r.status)).toEqual(["cancelled"]);
    expect(seen.errors).toEqual([]);
  });
});

describe("where a value comes from", () => {
  it("gives back the result's own claims when there is no search to ask", async () => {
    const service = createMockResearchService();
    const answer = service.evidence(null, "mock-A", "cpu", []);
    await wait(250);
    await expect(answer).resolves.toEqual({
      state: null,
      claims: [],
      withheldReason: null,
      from: "citations",
    });
  });
});
