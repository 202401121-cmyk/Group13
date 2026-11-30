/**
 * The questions page (/s/$sessionId/questions), drawn by its route module in a real router (US-32). The interview
 * hook is a stand-in the test sets and moves on, as the real one would after each reply: the page must show every
 * phase (loading, a question, a reply on its way, an error, the finished brief), send what the shopper picks, types,
 * skips, changes or forgets, keep focus where the shopper is, and announce each change to a screen reader.
 */
import type { AnyRoute } from "@tanstack/react-router";
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Route } from "@/routes/s.$sessionId.questions";
import type { InterviewState } from "@/lib/interview/reducer";
import {
  SESSION_ID,
  brief,
  fakeInterview,
  finishedStep,
  questionStep,
  stateWith,
} from "./helpers/fakeInterview";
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

const CPU_QUESTION = "CPU speed: how much does it matter to you?";
const BATTERY_QUESTION = "Battery life: how much does it matter to you?";

const scrolled = vi.fn();
const plainMatchMedia = window.matchMedia;
const plainFrame = window.requestAnimationFrame;
beforeEach(() => {
  Element.prototype.scrollIntoView = scrolled; // jsdom lays nothing out
  // A frame is the next task, so a test can wait for it.
  window.requestAnimationFrame = (cb: FrameRequestCallback) =>
    window.setTimeout(() => cb(performance.now()), 0);
});
afterEach(() => {
  unmountPage();
  fakeInterview.reset();
  scrolled.mockReset();
  window.matchMedia = plainMatchMedia;
  window.requestAnimationFrame = plainFrame;
});

const open = () =>
  renderPage(Route as AnyRoute, {
    path: "/s/$sessionId/questions",
    url: `/s/${SESSION_ID}/questions`,
  });
/** Moves the interview on, as the real hook does after a reply. */
async function moveTo(state: Partial<InterviewState>, thinking = false) {
  act(() => fakeInterview.set({ state: stateWith(state), thinking }));
  await settle();
}
const announced = () =>
  document.querySelector("p[aria-live='polite'][aria-atomic='true']")?.textContent ?? "";
const composer = () => document.getElementById("answer-input") as HTMLTextAreaElement;
const sent = () => fakeInterview.dispatch.mock.calls.map(([a]) => a);
const press = (key: string, init: KeyboardEventInit = {}, target: EventTarget = window) =>
  act(() => {
    target.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, ...init }));
  });

const asking = (overrides: Partial<InterviewState> = {}): Partial<InterviewState> => ({
  phase: "asking",
  step: questionStep("cpu"),
  ...overrides,
});

describe("the questions page while it loads", () => {
  it("names itself in the browser tab, and keeps out of search engines", () => {
    const { meta } = (Route.options.head as () => { meta: object[] })();
    expect(meta).toContainEqual({ title: "A few short questions — ShopSense" });
    expect(meta).toContainEqual({ name: "robots", content: "noindex" });
  });

  it("says it is loading until the session has been read, then until the hook is ready", async () => {
    await open();
    expect(fakeInterview.askedFor).toContain(SESSION_ID);
    expect(getByRole("status", "Loading")).toBeTruthy();
    act(() => fakeInterview.set({ session: { id: SESSION_ID, brief }, ready: false }));
    expect(getByRole("status", "Loading")).toBeTruthy();
    expect(fakeInterview.dispatch).not.toHaveBeenCalled();
  });

  it("says the search can't be found when this tab has no such session", async () => {
    fakeInterview.set({ session: null, ready: true });
    await open();
    expect(getByRole("heading", "We couldn't find this search")).toBeTruthy();
  });

  it("starts the interview as soon as the criteria are ready", async () => {
    fakeInterview.open({ phase: "criteria-ready" });
    await open();
    expect(sent()).toContainEqual({ type: "START" });
  });

  it("shows a placeholder question while the criteria load, with nothing to send yet", async () => {
    fakeInterview.open({ phase: "loading-criteria", criteria: [] });
    await open();
    expect(sent()).not.toContainEqual({ type: "START" });
    expect(
      document.querySelector("[aria-label='Loading question']")?.getAttribute("aria-busy"),
    ).toBe("true");
    expect(hasText("Question 1 up to 10")).toBe(true);
    expect(hasText("0 of 0 settled")).toBe(true);
    const bar = getByRole("progressbar", "Criteria settled");
    expect((bar.firstElementChild as HTMLElement).style.width).toBe("0%");
    expect(composer().disabled).toBe(true);
  });

  it("keeps the placeholder while the first question is asked for", async () => {
    fakeInterview.open({ phase: "starting" });
    await open();
    expect(document.querySelector("[aria-label='Loading question']")).not.toBeNull();
    expect(hasText("0 of 3 settled")).toBe(true);
  });

  it("says why the criteria failed, and Try again asks for them again", async () => {
    fakeInterview.open({ phase: "criteria-error", error: "The server took too long." });
    await open();
    expect(getByRole("alert").textContent).toContain("The server took too long.");
    await click(getByRole("button", "Try again"));
    expect(fakeInterview.retryCriteria).toHaveBeenCalledOnce();
  });

  it("has a plain sentence for a criteria failure with no message", async () => {
    fakeInterview.open({ phase: "criteria-error", error: null });
    await open();
    expect(getByRole("alert").textContent).toContain("We couldn't load the criteria.");
  });
});

describe("a question", () => {
  it("shows the question with its number, the progress and its quick replies, and reads it out", async () => {
    fakeInterview.open(
      asking({
        step: questionStep("battery"),
        answers: { cpu: { status: "answered", value: "High" } },
      }),
    );
    await open();
    expect(hasText("Question 3 up to 10")).toBe(true);
    expect(hasText("1 of 3 settled")).toBe(true);
    const bar = getByRole("progressbar", "Criteria settled");
    expect(bar.getAttribute("aria-valuenow")).toBe("1");
    expect(bar.getAttribute("aria-valuemax")).toBe("3");
    expect(getByRole("heading", BATTERY_QUESTION)).toBeTruthy();
    expect(getByRole("group", "Quick replies for question 3")).toBeTruthy();
    expect(announced()).toBe(BATTERY_QUESTION);
    expect(getByRole("link", "Criteria").getAttribute("href")).toBe(`/s/${SESSION_ID}/criteria`);
    expect(getByRole("link", "Jump to question").getAttribute("href")).toBe("#current-question");
  });

  it("numbers a question it can't place by how many are settled", async () => {
    fakeInterview.open(
      asking({
        step: questionStep("weight", { question: "Weight: does it matter?" }),
        answers: { cpu: { status: "answered", value: "High" } },
      }),
    );
    await open();
    expect(hasText("Question 2 up to 10")).toBe(true);
  });

  it("sends a quick reply, or a skip, when the shopper picks one", async () => {
    fakeInterview.open(asking());
    await open();
    await click(getByRole("button", /^2\s*Medium$/));
    await click(getByRole("button", "Skip this question"));
    expect(sent()).toEqual([
      { type: "SEND", text: "Medium" },
      { type: "SEND", text: null },
    ]);
  });

  it("shows a note, a notice and changed later questions above the question, and reads them first", async () => {
    fakeInterview.open(
      asking({
        step: questionStep("cpu", { note: "Good question: it is how fast code builds." }),
        notice: "Your last reply came too late.",
        laterChanged: true,
      }),
    );
    await open();
    expect(getByRole("status", /Later questions were updated$/)).toBeTruthy();
    expect(getByRole("status", /Your last reply came too late\.$/)).toBeTruthy();
    expect(hasText("Good question: it is how fast code builds.")).toBe(true);
    expect(announced()).toBe(
      `Your last reply came too late. Later questions were updated. Good question: it is how fast code builds. ${CPU_QUESTION}`,
    );
  });

  it("reopens a question being changed with the earlier answer picked", async () => {
    fakeInterview.open(
      asking({ revising: "cpu", answers: { cpu: { status: "answered", value: "High" } } }),
    );
    await open();
    expect(getByRole("button", /^3\s*High$/).getAttribute("aria-pressed")).toBe("true");
    expect(getByRole("button", /^1\s*Low$/).getAttribute("aria-pressed")).toBe("false");
  });

  it("reopens a question being changed with nothing picked when it had no answer", async () => {
    fakeInterview.open(asking({ revising: "cpu" }));
    await open();
    expect(getByRole("button", /^3\s*High$/).getAttribute("aria-pressed")).toBe("false");
  });
});

describe("a reply on its way", () => {
  it("locks the replies, hides 'later questions' and says it is thinking once that takes a while", async () => {
    fakeInterview.open(
      asking({
        phase: "sending",
        laterChanged: true,
        pending: { criterionId: "cpu", text: "High", revise: false },
      }),
      true,
    );
    await open();
    expect((getByRole("button", /^1\s*Low$/) as HTMLButtonElement).disabled).toBe(true);
    expect(queryByRole("status", /Later questions were updated$/)).toBeNull();
    expect(hasText("Thinking about your answer")).toBe(true);
    expect(announced()).toBe("Thinking about your answer.");
  });

  it("announces nothing new while a quick reply is on its way", async () => {
    fakeInterview.open(asking());
    await open();
    await moveTo(asking({ phase: "sending" }), false);
    expect(announced()).toBe(CPU_QUESTION);
  });

  it("shows a failed reply on its question, and Try again sends it again", async () => {
    fakeInterview.open(
      asking({
        phase: "error",
        error: "We couldn't reach ShopSense.",
        pending: { criterionId: "cpu", text: "High", revise: false },
      }),
    );
    await open();
    expect(getByRole("alert").textContent).toContain("We couldn't reach ShopSense.");
    expect(announced()).toBe("We couldn't reach ShopSense.");
    await click(getByRole("button", "Try again"));
    expect(sent()).toEqual([{ type: "RETRY" }]);
  });

  it("shows a failure with no question on the page itself, in plain words, with Try again", async () => {
    fakeInterview.open({ phase: "error", error: null, step: null, pending: null });
    await open();
    expect(getByRole("alert").textContent).toContain("Something went wrong.");
    expect(announced()).toBe("Something went wrong.");
    await click(getByRole("button", "Try again"));
    expect(sent()).toEqual([{ type: "RETRY" }]);
  });
});

describe("typing an answer", () => {
  it("sends what was typed, then empties the box and keeps focus in it for the next question", async () => {
    fakeInterview.open(asking());
    await open();
    await change(composer(), "about 8 hours");
    await click(getByRole("button", "Send"));
    expect(sent()).toEqual([{ type: "SEND", text: "about 8 hours" }]);
    await moveTo(asking({ phase: "sending" }));
    expect(composer().value).toBe("about 8 hours"); // kept until the reply succeeds
    await moveTo(asking({ step: questionStep("battery") }));
    expect(composer().value).toBe("");
    expect(document.activeElement).toBe(composer());
  });

  it("keeps the typed words when the reply fails", async () => {
    fakeInterview.open(asking());
    await open();
    await change(composer(), "about 8 hours");
    await click(getByRole("button", "Send"));
    await moveTo(asking({ phase: "sending" }));
    await moveTo(asking({ phase: "error", error: "We couldn't reach ShopSense." }));
    expect(composer().value).toBe("about 8 hours");
  });

  it("sends nothing for a blank answer", async () => {
    fakeInterview.open(asking());
    await open();
    await change(composer(), "   ");
    press("Enter", {}, composer());
    expect(sent()).toEqual([]);
  });

  it("shows the finished brief when the typed answer was the last one", async () => {
    fakeInterview.open(asking());
    await open();
    await change(composer(), "about 8 hours");
    await click(getByRole("button", "Send"));
    await moveTo(asking({ phase: "sending" }));
    await moveTo({ phase: "finished", step: finishedStep });
    expect(getByRole("heading", "Your brief is ready")).toBeTruthy();
    expect(composer()).toBeNull();
  });

  it("leaves the box alone after a quick reply", async () => {
    fakeInterview.open(asking());
    await open();
    await change(composer(), "half-typed");
    await click(getByRole("button", /^2\s*Medium$/));
    await moveTo(asking({ phase: "sending" }));
    await moveTo(asking({ step: questionStep("battery") }));
    expect(composer().value).toBe("half-typed");
  });
});

describe("number keys", () => {
  beforeEach(() => fakeInterview.open(asking()));

  it("pick the quick reply with that number", async () => {
    await open();
    press("3");
    expect(sent()).toEqual([{ type: "SEND", text: "High" }]);
  });

  it("do nothing with a modifier, past the replies, or for other keys", async () => {
    await open();
    press("1", { ctrlKey: true });
    press("1", { metaKey: true });
    press("1", { altKey: true });
    press("5");
    press("0");
    press("x");
    expect(sent()).toEqual([]);
  });

  it("type into a text box instead of picking", async () => {
    await open();
    press("1", {}, composer());
    const editable = document.body.appendChild(document.createElement("div"));
    Object.defineProperty(editable, "isContentEditable", { value: true });
    press("1", {}, editable);
    expect(sent()).toEqual([]);
  });

  it("do nothing while the exact value box is open", async () => {
    await open();
    await click(getByRole("button", "Set an exact value"));
    press("1");
    expect(sent()).toEqual([]);
  });

  it("do nothing while a reply is on its way, or with no question", async () => {
    await open();
    await moveTo(asking({ phase: "sending" }));
    press("1");
    await moveTo({ phase: "asking", step: null });
    press("1");
    expect(sent()).toEqual([]);
    expect(announced()).toBe(CPU_QUESTION); // no question: nothing new to read out
  });

  it("still pick a reply after a failed one", async () => {
    await open();
    await moveTo(asking({ phase: "error", error: "We couldn't reach ShopSense." }));
    press("1");
    expect(sent()).toEqual([{ type: "SEND", text: "Low" }]);
  });
});

describe("answers so far", () => {
  const answered = asking({
    step: questionStep("battery"),
    answers: { cpu: { status: "answered", value: "High" } },
  });

  it("Change reopens an earlier question, scrolling smoothly to it and moving focus there", async () => {
    fakeInterview.open(answered);
    await open();
    await click(getByRole("button", "Change CPU speed"));
    expect(sent()).toEqual([{ type: "GO_BACK", criterionId: "cpu" }]);
    expect(scrolled).toHaveBeenCalledWith({ block: "start", behavior: "smooth" });
    expect(document.activeElement?.id).toBe("current-question");
  });

  it("scrolls without motion when the shopper asked for less", async () => {
    window.matchMedia = ((query: string) => ({
      ...plainMatchMedia(query),
      matches: query.includes("prefers-reduced-motion"),
    })) as typeof window.matchMedia;
    fakeInterview.open(answered);
    await open();
    await click(getByRole("button", "Change CPU speed"));
    expect(scrolled).toHaveBeenCalledWith({ block: "start", behavior: "auto" });
  });

  it("Forget forgets a remembered answer, then moves focus to what the interview shows next", async () => {
    fakeInterview.open(
      asking({
        step: questionStep("battery"),
        answers: { cpu: { status: "remembered", value: "High" } },
        remembered: [
          {
            preferenceId: "pref_1",
            kind: "weight",
            text: "CPU speed: high importance",
            criterionId: "cpu",
            since: "2026-11-14",
          },
        ],
      }),
    );
    await open();
    await change(composer(), "kept words");
    await click(getByRole("button", "Forget CPU speed"));
    expect(sent()).toEqual([{ type: "FORGET", preferenceId: "pref_1" }]);
    await moveTo(asking({ phase: "sending", step: questionStep("battery") }));
    await moveTo(asking({ step: questionStep("cpu") }));
    expect(document.activeElement?.id).toBe("current-question");
    expect(composer().value).toBe("kept words"); // a forget never clears what the shopper typed
  });
});

describe("the finished brief", () => {
  it("shows the brief is ready with the last words and the skipped questions, and reads it out", async () => {
    fakeInterview.open({
      phase: "finished",
      step: finishedStep,
      notice: "Forgotten: CPU speed.",
      answers: {
        cpu: { status: "answered", value: "High" },
        battery: { status: "skipped", value: null },
      },
    });
    await open();
    expect(getByRole("heading", "Your brief is ready")).toBeTruthy();
    expect(hasText("That's everything we need.")).toBe(true);
    expect(hasText(/^Question \d/)).toBe(false);
    expect(composer()).toBeNull();
    expect(getByRole("progressbar", "Criteria settled").getAttribute("aria-valuenow")).toBe("3");
    expect(announced()).toBe(
      "Forgotten: CPU speed. That's everything we need. Your brief is ready.",
    );
    await click(getByRole("button", "Answer now: Battery life"));
    expect(sent()).toEqual([{ type: "GO_BACK", criterionId: "battery" }]);
  });

  it("reads out only that the brief is ready when there are no last words", async () => {
    fakeInterview.open({ phase: "finished", step: null });
    await open();
    expect(announced()).toBe("Your brief is ready.");
  });

  it("stays on the brief while a forget sent from it runs, or after it fails", async () => {
    fakeInterview.open({ phase: "sending", step: finishedStep });
    await open();
    expect(getByRole("heading", "Your brief is ready")).toBeTruthy();
    expect(queryByRole("group", /^Quick replies/)).toBeNull();
    await moveTo({ phase: "error", step: finishedStep, error: "We couldn't forget that." });
    expect(getByRole("heading", "Your brief is ready")).toBeTruthy();
    expect(getByRole("alert").textContent).toContain("We couldn't forget that.");
  });

  it("Review your brief opens the brief page", async () => {
    fakeInterview.open({ phase: "finished", step: finishedStep });
    await open();
    await click(getByRole("link", "Review your brief"));
    expect(await landedOn()).toBe(`/s/${SESSION_ID}/brief`);
  });
});
