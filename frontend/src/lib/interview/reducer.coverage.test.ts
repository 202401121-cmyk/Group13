import { describe, expect, it } from "vitest";
import {
  initialInterview,
  interviewReducer,
  toInterviewSnapshot,
  type InterviewState,
} from "./reducer";
import type { Criterion, RememberedView, Step } from "./types";

const criteria: Criterion[] = [
  { id: "cpu", title: "CPU speed", definition: "How fast it runs your code." },
  { id: "battery", title: "Battery life", definition: "Hours away from a plug." },
];
const step = (criterionId: string | null, kind: Step["kind"] = "question"): Step => ({
  kind,
  criterionId,
  question: criterionId ? `${criterionId}: how much does it matter to you?` : null,
  note: null,
  why: null,
  replies: [],
  terms: [],
});
const finished = step(null, "finished");
const remembered: RememberedView = {
  preferenceId: "pref_cpu",
  kind: "weight",
  text: "CPU speed: high importance",
  criterionId: "cpu",
  since: "2026-11-14",
};
const at = (over: Partial<InterviewState>): InterviewState => ({
  ...initialInterview,
  criteria,
  ...over,
});

describe("interview reducer: criteria", () => {
  it("goes back to loading, clearing the last error", () => {
    const s = interviewReducer(at({ phase: "criteria-error", error: "x" }), {
      type: "CRITERIA_LOADING",
    });
    expect(s).toMatchObject({ phase: "loading-criteria", error: null });
  });

  it("shows the message when the criteria fail to load", () => {
    const s = interviewReducer(initialInterview, { type: "CRITERIA_FAILED", message: "No luck." });
    expect(s).toMatchObject({ phase: "criteria-error", error: "No luck." });
  });
});

describe("interview reducer: START", () => {
  it("does nothing without criteria", () => {
    const s = { ...initialInterview, phase: "criteria-ready" as const };
    expect(interviewReducer(s, { type: "START" })).toBe(s);
  });

  it("does nothing when already starting", () => {
    const s = at({ phase: "starting" });
    expect(interviewReducer(s, { type: "START" })).toBe(s);
  });

  it("does nothing while a question is already showing", () => {
    const s = at({ phase: "asking", step: step("cpu") });
    expect(interviewReducer(s, { type: "START" })).toBe(s);
  });

  it("goes back to the question it had reached, without asking the backend", () => {
    const s = interviewReducer(at({ phase: "criteria-ready", step: step("cpu"), requestId: 3 }), {
      type: "START",
    });
    expect(s).toMatchObject({ phase: "asking", requestId: 3 });
  });

  it("goes back to the finished brief when the interview had finished", () => {
    const s = interviewReducer(at({ phase: "criteria-ready", step: finished }), { type: "START" });
    expect(s.phase).toBe("finished");
  });

  it("starts a new interview with a new request", () => {
    const s = interviewReducer(at({ phase: "criteria-ready", requestId: 3 }), { type: "START" });
    expect(s).toMatchObject({ phase: "starting", requestId: 4 });
  });
});

describe("interview reducer: SEND and replies", () => {
  it("ignores a reply of only spaces", () => {
    const s = at({ phase: "asking", step: step("cpu") });
    expect(interviewReducer(s, { type: "SEND", text: "   " })).toBe(s);
  });

  it("ignores a turn answer when no turn is waiting", () => {
    const s = at({ phase: "asking", step: step("cpu") });
    const result = { step: step("battery"), answers: {}, laterChanged: false };
    expect(interviewReducer(s, { type: "TURN_OK", result })).toBe(s);
  });

  it("stays on the question being changed while the backend answers about it", () => {
    const s = at({ phase: "sending", step: step("cpu"), revising: "cpu" });
    const next = interviewReducer(s, {
      type: "TURN_OK",
      result: { step: step("cpu", "answer_then_repeat"), answers: {}, laterChanged: false },
    });
    expect(next.revising).toBe("cpu");
  });

  it("keeps what it remembers when the answer doesn't say", () => {
    const s = at({ phase: "sending", step: step("cpu"), remembered: [remembered] });
    const next = interviewReducer(s, {
      type: "TURN_OK",
      result: { step: step("battery"), answers: {}, laterChanged: false },
    });
    expect(next.remembered).toBe(s.remembered);
  });

  it("ignores a failure when no turn is waiting", () => {
    const s = at({ phase: "asking", step: step("cpu") });
    expect(interviewReducer(s, { type: "TURN_FAILED", message: "x" })).toBe(s);
  });

  it("shows a failure to start", () => {
    const s = interviewReducer(at({ phase: "starting" }), { type: "TURN_FAILED", message: "x" });
    expect(s).toMatchObject({ phase: "error", error: "x" });
  });
});

describe("interview reducer: RETRY", () => {
  it("does nothing unless there was an error", () => {
    const s = at({ phase: "asking", step: step("cpu") });
    expect(interviewReducer(s, { type: "RETRY" })).toBe(s);
  });

  it("starts again when the failure was the start", () => {
    const s = interviewReducer(at({ phase: "error", error: "x", requestId: 2 }), { type: "RETRY" });
    expect(s).toMatchObject({ phase: "starting", error: null, requestId: 3 });
  });
});

describe("interview reducer: GO_BACK and FORGET", () => {
  it("cannot go back while a reply is on its way", () => {
    const s = at({ phase: "sending", step: step("battery") });
    expect(interviewReducer(s, { type: "GO_BACK", criterionId: "cpu" })).toBe(s);
  });

  it("cannot go back to a criterion it hasn't got", () => {
    const s = at({ phase: "asking", step: step("battery") });
    expect(interviewReducer(s, { type: "GO_BACK", criterionId: "gone" })).toBe(s);
  });

  it("cannot forget while the criteria are loading", () => {
    const s = at({ phase: "loading-criteria", remembered: [remembered] });
    expect(interviewReducer(s, { type: "FORGET", preferenceId: "pref_cpu" })).toBe(s);
  });
});

describe("toInterviewSnapshot", () => {
  it("saves criteria still loading or failed as ready when it has them", () => {
    expect(toInterviewSnapshot(at({ phase: "loading-criteria" })).phase).toBe("criteria-ready");
    expect(toInterviewSnapshot(at({ phase: "criteria-error" })).phase).toBe("criteria-ready");
  });

  it("saves them as loading when it has none", () => {
    expect(toInterviewSnapshot({ ...initialInterview, phase: "criteria-error" }).phase).toBe(
      "loading-criteria",
    );
  });

  it("saves a start under way as ready to start", () => {
    expect(toInterviewSnapshot(at({ phase: "starting" })).phase).toBe("criteria-ready");
  });

  it("saves a failed reply as the question it answered", () => {
    expect(toInterviewSnapshot(at({ phase: "error", step: step("cpu") })).phase).toBe("asking");
  });
});
