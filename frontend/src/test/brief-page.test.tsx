/**
 * The brief page (/s/$sessionId/brief, step 3 of 3), drawn by its route module in a real router (US-32). The
 * interview hook, the research controller and the interview service are stand-ins the test sets. The page must load
 * the rubric before it draws, open it for editing (or say why it can't), wait for the shopper's last change to save,
 * start research from the brief as edited, and fetch the results page's code once the shopper acts or after 3 s.
 */
import type { AnyRoute } from "@tanstack/react-router";
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Route } from "@/routes/s.$sessionId.brief";
import { ApiError } from "@/lib/api/client";
import { trackRubricSave } from "@/lib/interview/rubricSaves";
import { holdSearches } from "@/lib/results/searchWait";
import type { EditableRubric } from "@/lib/interview/types";
import type { RubricItem } from "@/lib/results/types";
import { loadSession, saveSession } from "@/lib/session/store";
import { SESSION_ID, brief, fakeInterview } from "./helpers/fakeInterview";
import {
  change,
  click,
  getByRole,
  hasText,
  landedOn,
  queryByRole,
  renderPage,
  settle,
  unmountPage,
} from "./helpers/memoryRouter";

vi.mock(
  "@/lib/interview/useInterview",
  async () => (await import("./helpers/fakeInterview")).interviewModule,
);

const research = vi.hoisted(() => ({
  isMock: true,
  state: { status: "briefReady", runId: 0 } as { status: string; runId: number },
  startResearch: vi.fn(() => true),
  leaveResearch: vi.fn(async () => "stopped" as const),
}));
vi.mock("@/lib/results/controller", () => ({
  useResearch: () => research.state,
  startResearch: research.startResearch,
  leaveResearch: research.leaveResearch,
  researchServiceInfo: () => ({ isMock: research.isMock }),
}));

const rubricService = vi.hoisted(() => ({
  loadRubric: vi.fn(),
  editRubric: vi.fn(),
  parseExclusions: vi.fn(),
}));
vi.mock("@/lib/interview/service", () => ({ getInterviewService: () => rubricService }));

const editable: EditableRubric = {
  rules: [
    { id: "r1", words: "16 GB RAM", active: true },
    { id: "r2", words: "Backlit keys", active: false },
  ],
  weights: [
    { key: "cpu", title: "CPU speed", weight: 8, share: 0.5, origin: "answer" },
    { key: "battery", title: "Battery life", weight: 8, share: 0.5, origin: "standard" },
  ],
  exclusions: [{ kind: "brand", value: "Zenith", always: false }],
};
const backendRubric: RubricItem[] = [
  { criterionId: "cpu", title: "CPU speed", weight: 9, origin: "answer" },
  { criterionId: "battery", title: "Battery life", weight: 4, origin: "standard" },
];

const plainFrame = window.requestAnimationFrame;
beforeEach(() => {
  window.requestAnimationFrame = (cb: FrameRequestCallback) =>
    window.setTimeout(() => cb(performance.now()), 0);
  saveSession({ id: SESSION_ID, brief });
});
afterEach(() => {
  unmountPage();
  vi.useRealTimers();
  vi.restoreAllMocks();
  fakeInterview.reset();
  research.isMock = true;
  research.state = { status: "briefReady", runId: 0 };
  research.startResearch.mockClear();
  research.leaveResearch.mockClear();
  rubricService.loadRubric.mockReset();
  sessionStorage.clear();
  window.requestAnimationFrame = plainFrame;
});

const open = () =>
  renderPage(Route as AnyRoute, { path: "/s/$sessionId/brief", url: `/s/${SESSION_ID}/brief` });
const startButton = () => getByRole("button", "Start research") as HTMLButtonElement;
const finished = {
  phase: "finished" as const,
  answers: { cpu: { status: "answered" as const, value: "High" } },
};

describe("the brief page while it loads", () => {
  it("names itself in the browser tab, and keeps out of search engines", () => {
    const { meta } = (Route.options.head as () => { meta: object[] })();
    expect(meta).toContainEqual({ title: "Your brief — ShopSense" });
    expect(meta).toContainEqual({ name: "robots", content: "noindex" });
  });

  it("says it is loading until the session has been read", async () => {
    await open();
    expect(fakeInterview.askedFor).toContain(SESSION_ID);
    expect(getByRole("status", "Loading")).toBeTruthy();
    act(() => fakeInterview.set({ session: { id: SESSION_ID, brief }, ready: false }));
    expect(getByRole("status", "Loading")).toBeTruthy();
    expect(rubricService.loadRubric).not.toHaveBeenCalled();
  });

  it("says the search can't be found when this tab has no such session", async () => {
    fakeInterview.set({ session: null, ready: true });
    await open();
    expect(getByRole("heading", "We couldn't find this search")).toBeTruthy();
  });

  it("keeps loading until the rubric to edit has loaded, so nothing moves", async () => {
    rubricService.loadRubric.mockReturnValue(new Promise(() => {}));
    fakeInterview.open(finished);
    await open();
    expect(rubricService.loadRubric).toHaveBeenCalledWith(SESSION_ID, {
      brief,
      items: expect.arrayContaining([expect.objectContaining({ criterionId: "cpu" })]),
    });
    expect(getByRole("status", "Loading")).toBeTruthy();
  });

  it("ignores a rubric that loads after the shopper has left", async () => {
    let loaded!: (r: EditableRubric) => void;
    rubricService.loadRubric.mockReturnValue(new Promise((resolve) => (loaded = resolve)));
    fakeInterview.open(finished);
    await open();
    unmountPage();
    loaded(editable);
    await settle();
    expect(document.body.textContent).toBe("");
  });
});

describe("the brief, open for editing", () => {
  beforeEach(() => {
    rubricService.loadRubric.mockResolvedValue(editable);
    fakeInterview.open(finished);
  });

  it("shows the product, the step, the editor and the preview scenarios", async () => {
    await open();
    expect(hasText("Step 3 of 3")).toBe(true);
    expect(getByRole("heading", "Your brief for a laptop")).toBeTruthy();
    expect(getByRole("heading", "What counts most")).toBeTruthy();
    expect(hasText("16 GB RAM")).toBe(true);
    expect(getByRole("combobox").querySelectorAll("option").length).toBeGreaterThan(1);
    expect(queryByRole("status", /^Finish the questions first/)).toBeNull();
    expect(startButton().disabled).toBe(false);
  });

  it("Start research starts from the brief as edited, with the scenario picked, then opens the results", async () => {
    await open();
    await change(getByRole("combobox") as HTMLSelectElement, "tie");
    await click(startButton());
    expect(research.startResearch).toHaveBeenCalledWith({
      sessionId: SESSION_ID,
      category: "laptop",
      rubric: [
        { criterionId: "cpu", title: "CPU speed", weight: 8, origin: "answer" },
        { criterionId: "battery", title: "Battery life", weight: 8, origin: "standard" },
      ],
      mustHaves: ["16 GB RAM"],
      exclusions: ["Zenith"],
      scenario: "tie",
    });
    expect(loadSession(SESSION_ID)?.stage).toBe("research");
    expect(research.leaveResearch).not.toHaveBeenCalled();
    expect(await landedOn()).toBe(`/s/${SESSION_ID}/results`);
  });

  it.each(["stopping", "attaching"])(
    "leaves a run that is %s before starting the new one",
    async (status) => {
      research.state = { status, runId: 1 };
      await open();
      await click(startButton());
      expect(research.leaveResearch).toHaveBeenCalledWith(SESSION_ID);
      expect(research.startResearch).toHaveBeenCalledOnce();
    },
  );

  it("leaves a run that is still going alone, for the results page to show", async () => {
    research.state = { status: "researching", runId: 1 };
    await open();
    await click(startButton());
    expect(research.leaveResearch).not.toHaveBeenCalled();
    expect(research.startResearch).toHaveBeenCalledOnce();
  });

  it("Change on a weight goes back to that question, keeping the interview at it", async () => {
    await open();
    await click(getByRole("button", "Change CPU speed"));
    expect(await landedOn()).toBe(`/s/${SESSION_ID}/questions`);
    expect(loadSession(SESSION_ID)?.interview?.revising).toBe("cpu");
  });

  it("Back to the questions goes back without changing anything", async () => {
    await open();
    await click(getByRole("link", "Back to the questions"));
    expect(await landedOn()).toBe(`/s/${SESSION_ID}/questions`);
    expect(loadSession(SESSION_ID)?.interview).toBeUndefined();
  });
});

describe("waiting for the last change to save", () => {
  beforeEach(() => {
    rubricService.loadRubric.mockResolvedValue(editable);
    fakeInterview.open(finished);
  });

  it("says it is saving once that takes 400 ms, then starts when the save lands", async () => {
    let landed!: (ok: boolean) => void;
    trackRubricSave(SESSION_ID, new Promise<boolean>((resolve) => (landed = resolve)));
    await open();
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    await click(startButton());
    expect(startButton().getAttribute("aria-busy")).toBe("true");
    expect(startButton().disabled).toBe(true);
    await act(async () => void (await vi.advanceTimersByTimeAsync(399)));
    expect(hasText("Saving your last change…")).toBe(false);
    await act(async () => void (await vi.advanceTimersByTimeAsync(1)));
    expect(getByRole("status", "Saving your last change…")).toBeTruthy();
    await act(async () => landed(true));
    await settle();
    expect(hasText("Saving your last change…")).toBe(false);
    expect(research.startResearch).toHaveBeenCalledOnce();
  });

  it("doesn't start when the last change failed to save, so the shopper can look first", async () => {
    let landed!: (ok: boolean) => void;
    trackRubricSave(SESSION_ID, new Promise<boolean>((resolve) => (landed = resolve)));
    await open();
    await click(startButton());
    await act(async () => landed(false));
    await settle();
    expect(research.startResearch).not.toHaveBeenCalled();
    expect(startButton().disabled).toBe(false);
    expect(startButton().getAttribute("aria-busy")).toBe("false");
  });
});

describe("over the search limit (US-47)", () => {
  beforeEach(() => {
    rubricService.loadRubric.mockResolvedValue(editable);
    fakeInterview.open(finished);
  });

  it("holds Start research, and says when the shopper can search again, until the wait is over", async () => {
    await open();
    expect(startButton().disabled).toBe(false);
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    await act(async () => holdSearches(3));
    expect(startButton().disabled).toBe(true);
    expect(getByRole("timer").textContent).toBe("You can search again in 3 seconds.");
    await act(async () => void (await vi.advanceTimersByTimeAsync(2000)));
    expect(getByRole("timer").textContent).toBe("You can search again in 1 second.");
    expect(startButton().disabled).toBe(true);
    await act(async () => void (await vi.advanceTimersByTimeAsync(1000)));
    expect(queryByRole("timer")).toBeNull();
    expect(startButton().disabled).toBe(false);
  });
});

describe("the brief when it can't be edited", () => {
  it("shows the weights worked out from the answers when there is no rubric to edit (mock mode)", async () => {
    rubricService.loadRubric.mockResolvedValue(null);
    fakeInterview.open(finished);
    await open();
    expect(queryByRole("alert")).toBeNull();
    expect(getByRole("heading", "Must have")).toBeTruthy();
    await click(startButton());
    expect(research.startResearch).toHaveBeenCalledWith(
      expect.objectContaining({
        mustHaves: [],
        exclusions: [],
        rubric: expect.arrayContaining([
          expect.objectContaining({ criterionId: "cpu", origin: "answer" }),
        ]),
        scenario: "success",
      }),
    );
  });

  it("Change on the plain brief goes back to that question", async () => {
    rubricService.loadRubric.mockResolvedValue(null);
    fakeInterview.open(finished);
    await open();
    await click(getByRole("button", "Change CPU speed"));
    expect(await landedOn()).toBe(`/s/${SESSION_ID}/questions`);
  });

  it("says why the rubric couldn't open, in the service's words, and shows the plain brief", async () => {
    rubricService.loadRubric.mockRejectedValue(
      new ApiError("network", "We couldn't reach ShopSense."),
    );
    fakeInterview.open(finished);
    await open();
    expect(getByRole("alert").textContent).toBe(
      "We couldn't open your brief for editing. We couldn't reach ShopSense.",
    );
    expect(getByRole("heading", "Must have")).toBeTruthy();
  });

  it("says only that it couldn't open the rubric when the failure has no words for the shopper", async () => {
    rubricService.loadRubric.mockRejectedValue(new Error("boom"));
    fakeInterview.open(finished);
    await open();
    expect(getByRole("alert").textContent).toBe("We couldn't open your brief for editing. ");
  });

  it("ignores a rubric failure that arrives after the shopper has left", async () => {
    let failed!: (e: Error) => void;
    rubricService.loadRubric.mockReturnValue(new Promise((_, reject) => (failed = reject)));
    fakeInterview.open(finished);
    await open();
    unmountPage();
    failed(new Error("late"));
    await settle();
    expect(document.body.textContent).toBe("");
  });
});

describe("live mode", () => {
  beforeEach(() => {
    research.isMock = false;
  });

  it("asks to finish the questions first while the backend has no weights, and can't start", async () => {
    fakeInterview.set({
      session: { id: SESSION_ID, brief: { ...brief, product: null } },
      ready: true,
    });
    fakeInterview.open({ phase: "asking", rubric: null });
    fakeInterview.set({ session: { id: SESSION_ID, brief: { ...brief, product: null } } });
    await open();
    expect(getByRole("heading", "Your brief for a product")).toBeTruthy();
    expect(
      getByRole(
        "status",
        "Finish the questions first. Then you'll see how much each one counts, and you can start the research.",
      ),
    ).toBeTruthy();
    expect(startButton().disabled).toBe(true);
    expect(rubricService.loadRubric).not.toHaveBeenCalled();
    expect(queryByRole("combobox")).toBeNull(); // no preview scenarios in live mode
  });

  it("starts from the backend's own weights, with no preview scenario", async () => {
    rubricService.loadRubric.mockResolvedValue(null);
    fakeInterview.open({ phase: "finished", rubric: backendRubric });
    await open();
    await click(startButton());
    expect(research.startResearch).toHaveBeenCalledWith(
      expect.objectContaining({ rubric: backendRubric, scenario: undefined }),
    );
  });
});

describe("fetching the results page's code early", () => {
  beforeEach(() => {
    rubricService.loadRubric.mockResolvedValue(null);
    fakeInterview.open(finished);
  });

  it.each(["pointerdown", "keydown", "touchstart"])(
    "fetches it once the shopper first acts (%s), and only once",
    async (type) => {
      const { router } = await open();
      const preload = vi.spyOn(router, "preloadRoute");
      act(() => void window.dispatchEvent(new Event(type)));
      act(() => void window.dispatchEvent(new Event("pointerdown")));
      expect(preload).toHaveBeenCalledOnce();
      expect(preload).toHaveBeenCalledWith({
        to: "/s/$sessionId/results",
        params: { sessionId: SESSION_ID },
      });
    },
  );

  it("fetches it after 3 s when the shopper hasn't acted", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const { router } = await open();
    const preload = vi.spyOn(router, "preloadRoute");
    await act(async () => void (await vi.advanceTimersByTimeAsync(2_999)));
    expect(preload).not.toHaveBeenCalled();
    await act(async () => void (await vi.advanceTimersByTimeAsync(1)));
    expect(preload).toHaveBeenCalledOnce();
  });

  it("shrugs off a failed fetch: the page then loads on click, as before", async () => {
    const { router } = await open();
    const preload = vi.spyOn(router, "preloadRoute").mockRejectedValue(new Error("offline"));
    act(() => void window.dispatchEvent(new Event("keydown")));
    await settle();
    expect(preload).toHaveBeenCalledOnce();
    expect(getByRole("heading", "Your brief for a laptop")).toBeTruthy();
  });

  it("fetches nothing once the shopper has left the page", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const { router } = await open();
    const preload = vi.spyOn(router, "preloadRoute");
    unmountPage();
    act(() => void window.dispatchEvent(new Event("pointerdown")));
    await act(async () => void (await vi.advanceTimersByTimeAsync(5_000)));
    expect(preload).not.toHaveBeenCalled();
  });
});
