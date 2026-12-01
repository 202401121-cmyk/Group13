/**
 * The results page (US-31, US-34, D-80), as its route renders it: every state of a run, keeping the address and the
 * run together, the leave and stop questions (and what happens when their code can't be loaded), and the tab title.
 * The research controller, the interview and the session store are stand-ins the test drives; nothing reaches a
 * network. Each test loads the page afresh, so the on-demand chunks load (or fail) as that test says.
 */
import { act, type ComponentType, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as harness from "@/test/helpers/routeHarness";
import { initialInterview } from "@/lib/interview/reducer";
import type { ResearchState } from "@/lib/results/machine";
import type { ResearchResult } from "@/lib/results/types";
import { rubricForBrief } from "@/lib/results/rubric";
import { researchInput } from "@/lib/results/view";
import type { Session } from "@/lib/session/store";

type ViewProps = {
  heading: string;
  sessionId: string | null;
  stopCameTooLate?: boolean;
  onRetry?: () => void;
};

const h = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  const gate = () => {
    let open: () => void = () => undefined;
    const wait = new Promise<void>((resolve) => (open = resolve));
    return { wait, open };
  };
  const state = {
    research: { status: "briefReady", runId: 0 } as ResearchState,
    listeners,
    interview: { session: undefined, ready: false, state: null } as {
      session: Session | null | undefined;
      ready: boolean;
      state: unknown;
    },
    isMock: false,
    viewFails: false,
    dialogFails: false,
    viewGate: null as ReturnType<typeof gate> | null,
    dialogGate: null as ReturnType<typeof gate> | null,
    viewProps: null as ViewProps | null,
    gate,
    setResearch(next: ResearchState) {
      state.research = next;
      listeners.forEach((l) => l());
    },
    attachResearch: vi.fn(),
    checkForResults: vi.fn(),
    leaveResearch: vi.fn(async (_id: string) => "stopped" as "stopped" | "tooLate" | "failed"),
    resetResearch: vi.fn(),
    retryResearch: vi.fn(),
    stopResearch: vi.fn(async (_id: string) => undefined),
    loadSession: vi.fn((_id: string): Session | null => null),
    saveSession: vi.fn(),
    toast: vi.fn(),
  };
  return state;
});

// The page is loaded afresh in each test, so the router stand-in is this file's own harness, never a reloaded copy.
vi.mock("@tanstack/react-router", () => harness.routerModule);
vi.mock("@/components/shopsense/PageShell", () => ({
  PageShell: ({ children }: { children: ReactNode }) => <main>{children}</main>,
}));
vi.mock("@/lib/results/controller", async () => {
  const { useSyncExternalStore } = await import("react");
  const subscribe = (l: () => void) => {
    h.listeners.add(l);
    return () => void h.listeners.delete(l);
  };
  return {
    useResearch: () => useSyncExternalStore(subscribe, () => h.research),
    getResearchState: () => h.research,
    attachResearch: h.attachResearch,
    checkForResults: h.checkForResults,
    leaveResearch: h.leaveResearch,
    researchServiceInfo: () => ({ isMock: h.isMock }),
    resetResearch: h.resetResearch,
    retryResearch: h.retryResearch,
    stopResearch: h.stopResearch,
  };
});
vi.mock("@/lib/interview/useInterview", () => ({ useInterview: () => h.interview }));
vi.mock("@/lib/session/store", () => ({ loadSession: h.loadSession, saveSession: h.saveSession }));
vi.mock("sonner", () => ({ toast: h.toast }));
/** The two chunks the page loads on demand: each waits for its gate, if the test set one, and fails if told to. */
function mockChunks() {
  vi.doMock("@/components/results/ResultsView", async () => {
    if (h.viewGate) await h.viewGate.wait;
    if (h.viewFails) throw new Error("chunk failed to load");
    return {
      ResultsView: (props: ViewProps) => {
        h.viewProps = props;
        return (
          <section>
            <h1>{props.heading}</h1>
            <button type="button" onClick={props.onRetry}>
              Search again
            </button>
          </section>
        );
      },
    };
  });
  vi.doMock("@/components/results/StopResearchDialog", async () => {
    if (h.dialogGate) await h.dialogGate.wait;
    if (h.dialogFails) throw new Error("chunk failed to load");
    return {
      default: ({
        leaving,
        onKeep,
        onStop,
      }: {
        leaving: boolean;
        onKeep: () => void;
        onStop: () => void;
      }) => (
        <div role="dialog" data-leaving={String(leaving)}>
          <button type="button" onClick={onKeep}>
            Keep searching
          </button>
          <button type="button" onClick={onStop}>
            Stop the search
          </button>
        </div>
      ),
    };
  });
}

const SID = "sess_abc123def456";
const PATH = `/s/${SID}/results`;
const BRIEF = {
  product: "Laptop",
  usedFor: "coding",
  budget: null,
  region: null,
  mustHaves: [],
  exclusions: [],
  source: "model" as const,
};
const SESSION: Session = { id: SID, brief: BRIEF };
const RESULT = { products: [] } as unknown as ResearchResult;

let Route: (typeof import("@/routes/s.$sessionId.results"))["Route"];

function researching(over: Partial<Extract<ResearchState, { status: "researching" }>> = {}) {
  return {
    status: "researching",
    runId: 1,
    searchId: "srch_1",
    events: [],
    startedAt: Date.now(),
    connection: "live",
    stopNote: null,
    ...over,
  } as ResearchState;
}

const done = (over: Partial<Extract<ResearchState, { status: "done" }>> = {}) =>
  ({
    status: "done",
    runId: 1,
    searchId: "srch_1",
    result: RESULT,
    stopCameTooLate: false,
    ...over,
  }) as ResearchState;

async function open(
  research: ResearchState,
  opts: { search?: Record<string, unknown>; session?: Session | null; ready?: boolean } = {},
) {
  h.research = research;
  h.interview = {
    session: opts.session === undefined ? SESSION : opts.session,
    ready: opts.ready ?? true,
    state: initialInterview,
  };
  harness.fakeRouter.params = { sessionId: SID };
  harness.fakeRouter.setSearch(opts.search ?? {});
  const Page = Route.options.component as ComponentType;
  await harness.mount(<Page />);
}

const become = (next: ResearchState) => harness.update(() => h.setResearch(next));
const navigations = () => harness.fakeRouter.navigate.mock.calls.map((c) => c[0]);
const dialog = () => document.querySelector('[role="dialog"]');
const liveRegion = () => document.querySelector('p.sr-only[aria-live="polite"]')?.textContent;

beforeEach(async () => {
  h.research = { status: "briefReady", runId: 0 };
  h.listeners.clear();
  h.isMock = false;
  h.viewFails = false;
  h.dialogFails = false;
  h.viewGate = null;
  h.dialogGate = null;
  h.viewProps = null;
  for (const fn of [
    h.attachResearch,
    h.checkForResults,
    h.leaveResearch,
    h.resetResearch,
    h.retryResearch,
    h.stopResearch,
    h.loadSession,
    h.saveSession,
    h.toast,
  ])
    fn.mockClear();
  h.loadSession.mockImplementation(() => null);
  h.leaveResearch.mockImplementation(async () => "stopped");
  mockChunks();
  vi.resetModules();
  ({ Route } = await import("@/routes/s.$sessionId.results"));
  harness.fakeRouter.clear();
  window.history.replaceState(null, "", PATH);
  document.title = "ShopSense";
});

afterEach(() => {
  harness.unmount();
  vi.useRealTimers();
  window.history.replaceState(null, "", "/");
});

describe("the results page's address", () => {
  it("keeps only the search ID, as text", () => {
    const validate = Route.options.validateSearch as (s: Record<string, unknown>) => unknown;
    expect(validate({ search: "srch_9", q: "laptop under 70k" })).toEqual({ search: "srch_9" });
    expect(validate({ search: 42 })).toEqual({ search: "42" });
    expect(validate({ search: null })).toEqual({});
    expect(validate({})).toEqual({});
  });

  it("is named for the tab and kept out of search engines", () => {
    const head = (Route.options.head as () => { meta: Record<string, string>[] })();
    expect(head.meta[0]).toEqual({ title: "Your results — ShopSense" });
    expect(head.meta).toContainEqual({ name: "robots", content: "noindex" });
  });
});

describe("before the run is known", () => {
  it("says the search can't be found when this tab has no such session", async () => {
    await open({ status: "briefReady", runId: 0 }, { session: null });
    expect(harness.heading()).toHaveTextContent("We couldn't find this search");
  });

  it("shows the loading page until the session and interview are read", async () => {
    await open({ status: "briefReady", runId: 0 }, { ready: false });
    expect(document.querySelector('[role="status"][aria-label="Loading"]')).not.toBeNull();
    expect(h.attachResearch).not.toHaveBeenCalled();
  });
});

describe("each state of a run", () => {
  it("starting: the heading for the product, a status line and the brief beside it", async () => {
    await open({ status: "starting", runId: 1 });
    expect(harness.heading()).toHaveTextContent("Researching laptops for you");
    expect(harness.byRole("status")).toEqual(["Starting your search"]);
    expect(document.querySelector('aside[aria-label="Your brief"]')).not.toBeNull();
    expect(harness.link("Back to your brief")?.getAttribute("href")).toBe(`/s/${SID}/brief`);
  });

  it("names the product 'product' when the brief has none", async () => {
    await open(
      { status: "starting", runId: 1 },
      { session: { id: SID, brief: { ...BRIEF, product: null } } },
    );
    expect(harness.heading()).toHaveTextContent("Researching products for you");
  });

  it("attaching: picks the search up again", async () => {
    await open(
      { status: "attaching", runId: 1, searchId: "srch_1" },
      { search: { search: "srch_1" } },
    );
    expect(harness.byRole("status")).toEqual(["Picking your search up again"]);
  });

  it("stopped: says so, moves focus to the heading, and links back to the brief", async () => {
    await open({ status: "stopped", runId: 1, searchId: null });
    expect(harness.heading()).toHaveTextContent("Search stopped");
    expect(document.activeElement).toBe(harness.heading());
    expect(harness.pageText()).toContain("Your brief and answers are kept");
    expect(harness.link("Back to your brief")?.getAttribute("href")).toBe(`/s/${SID}/brief`);
    expect(document.title).toBe("Search stopped | ShopSense");
  });

  it("a search the backend no longer has: says so, with focus on the heading", async () => {
    await open({ status: "error", runId: 1, searchId: null, kind: "notFound", message: null });
    expect(harness.heading()).toHaveTextContent("We can't find that search");
    expect(document.activeElement).toBe(harness.heading());
    expect(harness.pageText()).toContain("Finished searches are only kept for a while.");
  });

  it.each([
    ["network", null, "We lost the connection while researching. Your brief is safe."],
    [
      "busy",
      "ShopSense is busy. Please try again in a minute.",
      "ShopSense is busy. Please try again in a minute.",
    ],
    ["busy", null, "Something went wrong while researching. Your brief is safe."],
    ["unknown", "ignored", "Something went wrong while researching. Your brief is safe."],
  ] as const)("a %s failure (message %s) says: %s", async (kind, message, said) => {
    await open({ status: "error", runId: 1, searchId: null, kind, message });
    expect(harness.byRole("alert")).toEqual([said]);
    expect(document.title).toBe("Search problem | ShopSense");
    await harness.press(harness.button("Try again"));
    expect(h.retryResearch).toHaveBeenCalledWith(SID);
  });

  it("over the search limit: the backend's sentence, a countdown, and Try again held until it ends (US-47)", async () => {
    const said =
      "You've started a lot of searches in the last minute. Please wait a little, then try again.";
    await open({ status: "error", runId: 1, searchId: null, kind: "limited", message: said });
    expect(harness.byRole("alert")).toEqual([said]);
    const { holdSearches } = await import("@/lib/results/searchWait"); // the page's own copy
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    await act(async () => holdSearches(2));
    expect(harness.byRole("timer")).toEqual(["You can search again in 2 seconds."]);
    expect(harness.button("Try again")?.disabled).toBe(true);
    await act(async () => void (await vi.advanceTimersByTimeAsync(1000)));
    expect(harness.byRole("timer")).toEqual(["You can search again in 1 second."]);
    expect(harness.button("Try again")?.disabled).toBe(true);
    await act(async () => void (await vi.advanceTimersByTimeAsync(1000)));
    expect(harness.byRole("timer")).toEqual([]);
    expect(harness.button("Try again")?.disabled).toBe(false);
    vi.useRealTimers();
    await harness.press(harness.button("Try again"));
    expect(h.retryResearch).toHaveBeenCalledWith(SID);
  });

  it("took too long: says so, tries again, or goes back to the brief for good", async () => {
    await open({ status: "timedOut", runId: 1, searchId: null }, { search: { search: "srch_1" } });
    expect(harness.byRole("alert")[0]).toContain(
      "This search took too long, so we stopped waiting.",
    );
    expect(document.title).toBe("Search took too long | ShopSense");
    await harness.press(harness.button("Try again"));
    expect(h.retryResearch).toHaveBeenCalledWith(SID);

    h.resetResearch.mockImplementation(() => h.setResearch({ status: "briefReady", runId: 2 }));
    await harness.press(harness.button("Back to your brief"));
    expect(h.resetResearch).toHaveBeenCalledWith(SID);
    expect(navigations()).toContainEqual({ to: "/s/$sessionId/brief", params: { sessionId: SID } });
    // On its way out, the page neither picks the old search up again nor says the results have gone.
    expect(h.attachResearch).not.toHaveBeenCalled();
    expect(harness.pageText()).not.toContain("Picking your search up again");
    expect(harness.pageText()).not.toContain("These results aren't here any more");
  });

  it("no run and no search in the address: the results have gone, and the brief is still here", async () => {
    await open({ status: "briefReady", runId: 0 });
    expect(harness.heading()).toHaveTextContent("These results aren't here any more");
    expect(harness.link("Back to your brief")?.getAttribute("href")).toBe(`/s/${SID}/brief`);
    expect(document.querySelector("aside")).toBeNull();
    expect(h.attachResearch).not.toHaveBeenCalled();
    expect(harness.fakeRouter.navigate).not.toHaveBeenCalled();
    expect(document.title).toBe("ShopSense");
  });
});

describe("the results", () => {
  it("say they are opening until the view has loaded, then show it for this session", async () => {
    h.viewGate = h.gate();
    await open(done({ stopCameTooLate: true }), { search: { search: "srch_1" } });
    expect(harness.byRole("status")).toEqual(["Opening your results…"]);
    expect(document.title).toBe("Results ready | ShopSense");

    await harness.update(() => h.viewGate!.open());
    expect(harness.heading()).toHaveTextContent("Results for your laptop");
    expect(h.viewProps).toMatchObject({ sessionId: SID, stopCameTooLate: true });
    await harness.press(harness.button("Search again"));
    expect(h.retryResearch).toHaveBeenCalledWith(SID);
  });

  it("say so when the view can't be loaded, and try again when asked", async () => {
    h.viewFails = true;
    await open(done(), { search: { search: "srch_1" } });
    expect(harness.byRole("alert")[0]).toContain(
      "We couldn't open your results. Check your connection and try again.",
    );
    h.viewFails = false;
    await harness.press(harness.button("Try again"));
    expect(harness.heading()).toHaveTextContent("Results for your laptop");
  });

  it("an LLM outage is a problem in the tab title, not results", async () => {
    await open(done({ result: { ...RESULT, llmUnavailable: true } }), {
      search: { search: "srch_1" },
    });
    expect(document.title).toBe("Search problem | ShopSense");
  });

  it("mark the session's stage as results once", async () => {
    h.loadSession.mockImplementation(() => ({ ...SESSION, stage: "research" }));
    await open(done(), { search: { search: "srch_1" } });
    expect(h.saveSession).toHaveBeenCalledWith({ ...SESSION, stage: "results" });
  });

  it("leave a session already at results, or gone from storage, as it is", async () => {
    h.loadSession.mockImplementation(() => ({ ...SESSION, stage: "results" }));
    await open(done(), { search: { search: "srch_1" } });
    h.loadSession.mockImplementation(() => null);
    await become(researching({ runId: 2 }));
    await become(done({ runId: 2 }));
    expect(h.loadSession).toHaveBeenCalledTimes(2);
    expect(h.saveSession).not.toHaveBeenCalled();
  });

  it("a view or dialog that loads after the page has gone is left alone", async () => {
    h.viewGate = h.gate();
    h.dialogGate = h.gate();
    await open(researching());
    harness.unmount();
    await harness.update(() => {
      h.viewGate!.open();
      h.dialogGate!.open();
    });
    expect(document.body.innerHTML).toBe("");
  });

  it("a view or dialog that fails after the page has gone is left alone", async () => {
    h.viewGate = h.gate();
    h.dialogGate = h.gate();
    h.viewFails = true;
    h.dialogFails = true;
    await open(researching());
    harness.unmount();
    await harness.update(() => {
      h.viewGate!.open();
      h.dialogGate!.open();
    });
    expect(document.body.innerHTML).toBe("");
  });
});

describe("keeping the address and the run together", () => {
  it("writes a new run's search ID into the address, once, in place", async () => {
    await open(researching());
    expect(navigations()).toEqual([
      {
        to: "/s/$sessionId/results",
        params: { sessionId: SID },
        search: { search: "srch_1" },
        replace: true,
      },
    ]);
    await become(
      researching({
        events: [{ id: 1, stage: "research", status: "started", message: "", sources: {} }],
      }),
    );
    expect(harness.fakeRouter.navigate).toHaveBeenCalledTimes(1);
    expect(document.title).toBe("Researching... | ShopSense");
  });

  it("doesn't write it twice while the first write is on its way", async () => {
    harness.fakeRouter.navigate.mockImplementation(async () => undefined); // the address doesn't change yet
    await open(researching());
    await become(researching({ connection: "quiet" }));
    expect(harness.fakeRouter.navigate).toHaveBeenCalledTimes(1);
  });

  it("writes the new ID over an older one while the run goes on", async () => {
    await open(researching({ searchId: "srch_2" }), { search: { search: "srch_1" } });
    expect(navigations()[0]).toMatchObject({ search: { search: "srch_2" } });
    expect(h.attachResearch).not.toHaveBeenCalled();
  });

  it("doesn't write while the browser is on another page, and does once it comes back", async () => {
    window.history.replaceState(null, "", "/somewhere-else");
    await open(researching());
    expect(harness.fakeRouter.navigate).not.toHaveBeenCalled();
    window.history.replaceState(null, "", PATH);
    await harness.update(() => window.dispatchEvent(new PopStateEvent("popstate")));
    expect(navigations()[0]).toMatchObject({ search: { search: "srch_1" } });
  });

  it("after a reload, reads the address's search from the backend, with the live rubric", async () => {
    await open({ status: "briefReady", runId: 0 }, { search: { search: "srch_9" } });
    expect(harness.byRole("status")).toEqual(["Picking your search up again"]);
    expect(h.attachResearch).toHaveBeenCalledWith(researchInput(SID, BRIEF, []), "srch_9");
  });

  it("in mock mode, the rubric comes from the interview", async () => {
    h.isMock = true;
    await open({ status: "briefReady", runId: 0 }, { search: { search: "srch_9" } });
    const rubric = rubricForBrief(initialInterview, false) ?? [];
    expect(h.attachResearch).toHaveBeenCalledWith(researchInput(SID, BRIEF, rubric), "srch_9");
  });

  it("coming back to an earlier search, after another has ended, reads the earlier one", async () => {
    await open(done({ searchId: "srch_2" }), { search: { search: "srch_1" } });
    expect(h.attachResearch).toHaveBeenCalledWith(
      expect.objectContaining({ sessionId: SID }),
      "srch_1",
    );
    expect(harness.fakeRouter.navigate).not.toHaveBeenCalled();
  });

  it("an ended run with no ID of its own reads nothing", async () => {
    await open({ status: "stopped", runId: 1, searchId: null }, { search: { search: "srch_1" } });
    expect(h.attachResearch).not.toHaveBeenCalled();
  });

  it("an ID on its way into the address, with the run since ended, is left to arrive", async () => {
    harness.fakeRouter.navigate.mockImplementation(async () => undefined);
    await open(researching({ searchId: "srch_2" }), { search: { search: "srch_1" } });
    expect(harness.fakeRouter.navigate).toHaveBeenCalledTimes(1);
    await become(done({ searchId: "srch_2" }));
    expect(h.attachResearch).not.toHaveBeenCalled();
    expect(harness.fakeRouter.navigate).toHaveBeenCalledTimes(1);
  });

  it("waits while the leave question is open, and writes once the shopper stays", async () => {
    await open(researching(), { search: { search: "srch_1" } });
    await harness.update(() => harness.fakeRouter.setBlocked(true));
    await become(researching({ runId: 2, searchId: "srch_2" }));
    expect(harness.fakeRouter.navigate).not.toHaveBeenCalled();
    await harness.press(harness.button("Keep searching"));
    expect(harness.fakeRouter.reset).toHaveBeenCalledTimes(1);
    expect(navigations()[0]).toMatchObject({ search: { search: "srch_2" } });
  });
});

describe("while research runs", () => {
  it("shows the steps, the time taken, and a live announcement", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    vi.setSystemTime(new Date("2026-12-01T10:00:00Z"));
    await open(
      researching({
        startedAt: Date.now() - 65_000,
        events: [{ id: 1, stage: "research", status: "started", message: "", sources: {} }],
      }),
    );
    expect(harness.pageText()).toContain("This can take up to 2½ minutes.");
    expect(harness.pageText()).toContain("Elapsed time: 1 min 5 s");
    expect(liveRegion()).toBe("Finding reviews, videos and discussions: running.");
    expect(harness.pageText()).not.toContain("Preview: simulated progress");
    await harness.update(() => vi.advanceTimersByTime(1000));
    expect(harness.pageText()).toContain("Elapsed time: 1 min 6 s");
  });

  it("in mock mode, says the progress is simulated", async () => {
    h.isMock = true;
    await open(researching());
    expect(harness.pageText()).toContain("Preview: simulated progress from mock data");
  });

  it.each([
    [
      "quiet",
      "We haven't heard from ShopSense for a minute. Your search may still be running.",
      false,
    ],
    ["checking", "Checking for results.", true],
    ["unreachable", "We still can't reach ShopSense. Check your connection and try again.", false],
  ] as const)(
    "a %s connection says so, and lets the shopper check for results",
    async (connection, words, busy) => {
      await open(researching({ connection, stopNote: "tooLate" }));
      expect(harness.pageText()).toContain(words);
      expect(liveRegion()).toBe(words); // the connection's news comes first
      const check = harness.button("Check for results")!;
      expect(check.disabled).toBe(busy);
      expect(check.getAttribute("aria-busy")).toBe(String(busy));
      if (!busy) {
        await harness.press(check);
        expect(h.checkForResults).toHaveBeenCalledWith(SID);
      }
    },
  );

  it("a stop that failed says the search is still running", async () => {
    await open(researching({ stopNote: "failed" }));
    expect(harness.byRole("alert")).toEqual([
      "We couldn't stop this search, so it's still running. Please try again in a moment.",
    ]);
    expect(harness.button("Stop research")).toBeDefined();
  });

  it("a stop that came too late says so, and offers no Stop button", async () => {
    await open(researching({ stopNote: "tooLate" }));
    expect(harness.pageText()).toContain(
      "This search has nearly finished, so it's too late to stop it.",
    );
    expect(liveRegion()).toBe("This search has nearly finished, so it's too late to stop it.");
    expect(harness.button("Stop research")).toBeUndefined();
  });

  it("stopping: says it is stopping, with no Stop button", async () => {
    await open({
      status: "stopping",
      runId: 1,
      searchId: "srch_1",
      events: [],
      startedAt: Date.now(),
      connection: "live",
      accepted: false,
    });
    expect(harness.pageText()).toContain("Stopping your search");
    expect(liveRegion()).toBe("Stopping your search");
    expect(harness.button("Stop research")).toBeUndefined();
    expect(document.title).toBe("ShopSense");
  });
});

describe("Stop research", () => {
  it("asks first; keeping the search closes the question", async () => {
    await open(researching(), { search: { search: "srch_1" } });
    await harness.press(harness.button("Stop research"));
    expect(dialog()?.getAttribute("data-leaving")).toBe("false");
    await harness.press(harness.button("Keep searching"));
    expect(dialog()).toBeNull();
    expect(h.stopResearch).not.toHaveBeenCalled();
  });

  it("stops the search when the shopper confirms", async () => {
    await open(researching(), { search: { search: "srch_1" } });
    await harness.press(harness.button("Stop research"));
    await harness.press(harness.button("Stop the search"));
    expect(h.stopResearch).toHaveBeenCalledWith(SID);
    expect(dialog()).toBeNull();
  });

  it("with no dialog to ask in, the button itself stops the search", async () => {
    h.dialogFails = true;
    await open(researching(), { search: { search: "srch_1" } });
    await harness.press(harness.button("Stop research"));
    expect(h.stopResearch).toHaveBeenCalledWith(SID);
  });

  it("pressed while the dialog loads, and it then fails to load: the search is stopped", async () => {
    h.dialogGate = h.gate();
    h.dialogFails = true;
    await open(researching(), { search: { search: "srch_1" } });
    await harness.press(harness.button("Stop research"));
    expect(h.stopResearch).not.toHaveBeenCalled();
    await harness.update(() => h.dialogGate!.open());
    expect(h.stopResearch).toHaveBeenCalledTimes(1);
  });

  it("pressed while the dialog loads, but a new run started since: that run is not stopped", async () => {
    h.dialogGate = h.gate();
    h.dialogFails = true;
    await open(researching(), { search: { search: "srch_1" } });
    await harness.press(harness.button("Stop research"));
    await become(researching({ runId: 2 }));
    await harness.update(() => h.dialogGate!.open());
    expect(h.stopResearch).not.toHaveBeenCalled();
  });
});

describe("leaving the page while research runs", () => {
  it("blocks only a move to another page while the run is starting or running", async () => {
    await open(researching(), { search: { search: "srch_1" } });
    const block = harness.fakeRouter.blockerOptions!.shouldBlockFn;
    const move = (from: string, to: string) => ({
      current: { pathname: from },
      next: { pathname: to },
    });
    expect(block(move(PATH, "/"))).toBe(true);
    expect(block(move(PATH, PATH))).toBe(false);
    h.research = { status: "starting", runId: 1 };
    expect(block(move(PATH, "/"))).toBe(true);
    h.research = done();
    expect(block(move(PATH, "/"))).toBe(false);
  });

  it("asks whether to stop; staying keeps the search", async () => {
    await open(researching(), { search: { search: "srch_1" } });
    await harness.update(() => harness.fakeRouter.setBlocked(true));
    expect(dialog()?.getAttribute("data-leaving")).toBe("true");
    await harness.press(harness.button("Keep searching"));
    expect(harness.fakeRouter.reset).toHaveBeenCalledTimes(1);
    expect(dialog()).toBeNull();
  });

  it.each([
    ["stopped", "Search stopped"],
    ["tooLate", "That search had nearly finished, so it wasn't stopped."],
    ["failed", "We couldn't stop that search. It will end by itself soon."],
  ] as const)(
    "leaving stops the search, and a message says how it went (%s)",
    async (outcome, message) => {
      h.leaveResearch.mockImplementation(async () => outcome);
      await open(researching(), { search: { search: "srch_1" } });
      await harness.update(() => harness.fakeRouter.setBlocked(true));
      await harness.press(harness.button("Stop the search"));
      expect(h.leaveResearch).toHaveBeenCalledWith(SID);
      expect(harness.fakeRouter.proceed).toHaveBeenCalledTimes(1);
      expect(h.toast).toHaveBeenCalledWith(message);
    },
  );

  it("a question about a search that has since ended is dropped, so its results are worth staying for", async () => {
    await open(researching(), { search: { search: "srch_1" } });
    await harness.update(() => harness.fakeRouter.setBlocked(true));
    await become(done());
    expect(harness.fakeRouter.reset).toHaveBeenCalledTimes(1);
    expect(dialog()).toBeNull();
  });

  it("with no dialog to ask in, the shopper who chose to leave is let go, and the search stopped", async () => {
    h.dialogFails = true;
    await open(researching(), { search: { search: "srch_1" } });
    await harness.update(() => harness.fakeRouter.setBlocked(true));
    expect(h.leaveResearch).toHaveBeenCalledWith(SID);
    expect(harness.fakeRouter.proceed).toHaveBeenCalledTimes(1);
    expect(h.toast).toHaveBeenCalledWith("Search stopped");
  });
});
