/**
 * The research controller's remaining paths (US-12): an unexpected failure, actions that don't fit the run's state,
 * a late answer after the shopper left, and the hook the screens subscribe with. The service is faked, and time is
 * fake: no backend and no real waiting.
 */
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  attachResearch,
  checkForResults,
  getResearchState,
  leaveResearch,
  researchServiceInfo,
  resetResearch,
  retryResearch,
  sourcesFor,
  startResearch,
  stopResearch,
  useResearch,
} from "./controller";
import type {
  ClaimView,
  FollowHandlers,
  ResearchInput,
  ResearchResult,
  ResearchService,
  RunSnapshot,
} from "./types";
import { QUIET_AFTER_MS } from "./types";

const fake = vi.hoisted(() => ({ service: null as unknown }));
vi.mock("./service", () => ({ getResearchService: () => fake.service }));

const SEARCH = `srch_${"c".repeat(24)}`;
const RESULT = {
  products: [],
  leftOut: [],
  couldntCheck: [],
  saved: true,
  source: "live",
} as ResearchResult;
const run = (over: Partial<RunSnapshot> = {}): RunSnapshot => ({
  searchId: SEARCH,
  status: "running",
  startedAt: Date.now(),
  events: [],
  result: null,
  ...over,
});

let sessions = 0;
let input: ResearchInput;
let id: string;
let streams: FollowHandlers[];

function service(over: Partial<ResearchService> = {}): ResearchService {
  const s: ResearchService = {
    isMock: false,
    start: vi.fn(() => Promise.resolve(SEARCH)),
    read: vi.fn(() => Promise.resolve(run())),
    follow: vi.fn((_id, _input, handlers: FollowHandlers) => {
      streams.push(handlers);
      return () => {};
    }),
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
  fake.service = s;
  return s;
}

const flush = () => vi.advanceTimersByTimeAsync(0);

beforeEach(() => {
  vi.useFakeTimers();
  streams = [];
  sessions += 1;
  id = `sess_controllercov${sessions}`;
  input = { sessionId: id, category: "laptop", rubric: [], mustHaves: [], exclusions: [] };
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

async function researching() {
  const s = service();
  startResearch(input);
  await flush();
  expect(getResearchState(id).status).toBe("researching");
  return s;
}

describe("failures", () => {
  it("an error that isn't the service's own shows as unknown, with no message to repeat", async () => {
    service({ start: vi.fn(() => Promise.reject(new TypeError("boom"))) });
    startResearch(input);
    await flush();
    expect(getResearchState(id)).toMatchObject({ status: "error", kind: "unknown", message: null });
  });
});

describe("actions that don't fit the run", () => {
  it("attaching while a run is going does nothing", async () => {
    const s = await researching();
    expect(attachResearch(input, SEARCH)).toBe(false);
    expect(s.read).not.toHaveBeenCalled();
  });

  it("a read that comes back after the shopper left is ignored", async () => {
    let answer: (r: RunSnapshot) => void = () => {};
    const s = service({
      read: vi.fn(() => new Promise<RunSnapshot>((resolve) => (answer = resolve))),
    });
    attachResearch(input, SEARCH);
    await expect(leaveResearch(id)).resolves.toBe("stopped");
    answer(run({ status: "done", result: RESULT }));
    await flush();
    expect(getResearchState(id).status).toBe("briefReady");
    expect(s.follow).not.toHaveBeenCalled();
  });

  it("retrying a session that never searched does nothing", () => {
    const s = service();
    expect(retryResearch(`sess_neverstarted${sessions}`)).toBe(false);
    expect(s.start).not.toHaveBeenCalled();
  });

  it("stopping when nothing is researching asks the backend nothing", async () => {
    const s = service();
    await stopResearch(id);
    expect(s.cancel).not.toHaveBeenCalled();
    expect(getResearchState(id).status).toBe("briefReady");
  });

  it("leaving a finished run has nothing to stop", async () => {
    const s = await researching();
    streams.at(-1)!.onEnd(run({ status: "done", result: RESULT }));
    await expect(leaveResearch(id)).resolves.toBe("stopped");
    expect(s.cancel).not.toHaveBeenCalled();
  });

  it("checking for results when no run is following does nothing", () => {
    const s = service();
    checkForResults(id);
    expect(s.read).not.toHaveBeenCalled();
  });

  it("checking again while a check is on its way reads the run once", async () => {
    const s = await researching();
    vi.mocked(s.read).mockReturnValue(new Promise(() => {}));
    checkForResults(id);
    expect(getResearchState(id)).toMatchObject({ connection: "checking" });
    checkForResults(id);
    expect(s.read).toHaveBeenCalledTimes(1);
  });

  it("a check that comes back after the shopper left changes nothing and waits for no news", async () => {
    const s = await researching();
    let answer: (r: RunSnapshot) => void = () => {};
    vi.mocked(s.read).mockReturnValue(new Promise<RunSnapshot>((resolve) => (answer = resolve)));
    checkForResults(id);
    await leaveResearch(id);
    answer(run());
    await flush();
    await vi.advanceTimersByTimeAsync(QUIET_AFTER_MS);
    expect(getResearchState(id).status).toBe("briefReady");
    expect(s.follow).toHaveBeenCalledTimes(1);
  });

  it("an end that is neither a result, a stop nor a failure leaves the run going", async () => {
    await researching();
    streams.at(-1)!.onEnd(run({ status: "done", result: null }));
    expect(getResearchState(id)).toMatchObject({ status: "researching", connection: "live" });
  });
});

describe("reset", () => {
  it("resets a finished run, and leaves a running one alone", async () => {
    await researching();
    resetResearch(id);
    expect(getResearchState(id).status).toBe("researching");
    streams.at(-1)!.onEnd(run({ status: "failed" }));
    expect(getResearchState(id).status).toBe("error");
    resetResearch(id);
    expect(getResearchState(id).status).toBe("briefReady");
  });
});

describe("useResearch", () => {
  function Status({ session }: { session: string }) {
    return createElement("p", null, useResearch(session).status);
  }

  it("re-renders with each change of state, and stops listening when unmounted", async () => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    const s = service();
    const host = document.createElement("div");
    const root = createRoot(host);
    // Each listener put in a set while it is on screen (it subscribes again as it re-renders): the run's, and React's.
    const subscribed: [Set<unknown>, unknown][] = [];
    const add = Set.prototype.add;
    const adding = vi.spyOn(Set.prototype, "add").mockImplementation(function (
      this: Set<unknown>,
      value,
    ) {
      if (typeof value === "function") subscribed.push([this, value]);
      return add.call(this, value);
    });
    act(() => root.render(createElement(Status, { session: id })));
    expect(host.textContent).toBe("briefReady");
    act(() => {
      startResearch(input);
    });
    expect(host.textContent).toBe("starting");
    await act(flush);
    expect(host.textContent).toBe("researching");
    expect(subscribed.some(([set, listener]) => set.has(listener))).toBe(true); // listening while mounted
    act(() => root.unmount());
    adding.mockRestore();
    // None is left: a change of state after this reaches no listener of the unmounted screen.
    expect(subscribed.filter(([set, listener]) => set.has(listener))).toEqual([]);
    streams.at(-1)!.onEnd(run({ status: "done", result: RESULT }));
    expect(getResearchState(id).status).toBe("done");
    expect(host.textContent).toBe("");
    expect(s.follow).toHaveBeenCalledTimes(1);
  });

  it("shows the ready state on the server, whatever the run in memory", async () => {
    await researching();
    expect(renderToString(createElement(Status, { session: id }))).toBe("<p>briefReady</p>");
  });
});

describe("service pass-throughs", () => {
  it("says whether the service is the mock", () => {
    service({ isMock: true });
    expect(researchServiceInfo()).toEqual({ isMock: true });
  });

  it("asks the service where a value comes from", async () => {
    const s = service();
    const fallback: ClaimView[] = [];
    await expect(sourcesFor(SEARCH, "p1", "battery", fallback)).resolves.toMatchObject({
      from: "route",
    });
    expect(s.evidence).toHaveBeenCalledWith(SEARCH, "p1", "battery", fallback);
  });
});
