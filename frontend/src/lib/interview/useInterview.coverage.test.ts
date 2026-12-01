import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Brief } from "@/lib/request/types";
import { saveSession, type Session } from "@/lib/session/store";
import type { InterviewState } from "./reducer";
import type {
  CriteriaResult,
  Criterion,
  InterviewService,
  RememberedView,
  Step,
  TurnInput,
  TurnResult,
} from "./types";

const fake = vi.hoisted(() => ({
  getCriteria: vi.fn(),
  turn: vi.fn(),
  forget: vi.fn(),
  memoryForget: vi.fn(),
}));

vi.mock("./service", () => ({
  getInterviewService: (): Partial<InterviewService> => ({
    getCriteria: fake.getCriteria,
    turn: fake.turn,
    forget: fake.forget,
  }),
}));
vi.mock("@/lib/account/memoryService", () => ({
  getMemoryService: () => ({ forget: fake.memoryForget }),
}));

const { rememberedLabel, THINKING_DELAY_MS, useInterview } = await import("./useInterview");

const SID = "sess_0123456789abcdef01234567";
const brief: Brief = {
  product: "Laptop",
  usedFor: "Coding",
  budget: null,
  region: "India",
  mustHaves: [],
  exclusions: [],
  source: "model",
};
const criteria: Criterion[] = [
  { id: "cpu", title: "CPU speed", definition: "How fast it runs your code." },
  { id: "battery", title: "Battery life", definition: "Hours away from a plug." },
];
const question = (criterionId: string): Step => ({
  kind: "question",
  criterionId,
  question: `${criterionId}: how much does it matter to you?`,
  note: null,
  why: null,
  replies: ["Low", "Medium", "High"],
  terms: [],
});
const turnResult = (criterionId: string, answers: TurnResult["answers"] = {}): TurnResult => ({
  step: question(criterionId),
  answers,
  laterChanged: false,
});
const remembered: RememberedView = {
  preferenceId: "pref_cpu",
  kind: "weight",
  text: "CPU speed: high importance",
  criterionId: "cpu",
  since: "2026-11-14",
};

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const flush = () =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
const advance = (ms: number) =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });

function storeSession(interview?: Partial<InterviewState>) {
  const s: Session = { id: SID, brief, ...(interview ? { interview } : {}) };
  saveSession(s);
}
const stored = () =>
  JSON.parse(sessionStorage.getItem(`shopsense.session.${SID}`) ?? "null") as Session | null;

type Hook = ReturnType<typeof useInterview>;
let root: Root | null = null;

/** Renders the hook in a component and gives back what it returned last. */
function renderInterview() {
  const result = { current: null as unknown as Hook };
  function Probe() {
    result.current = useInterview(SID);
    return null;
  }
  root = createRoot(document.body.appendChild(document.createElement("div")));
  act(() => root?.render(createElement(Probe)));
  return { result };
}

async function open(interview?: Partial<InterviewState>) {
  storeSession(interview);
  const hook = renderInterview();
  await flush();
  return hook;
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.useFakeTimers();
  sessionStorage.clear();
  fake.getCriteria.mockReset();
  fake.turn.mockReset();
  fake.forget.mockReset();
  fake.memoryForget.mockReset();
});
afterEach(() => {
  act(() => root?.unmount());
  root = null;
  vi.useRealTimers();
});

describe("rememberedLabel", () => {
  it("names a remembered weight by its criterion's title", () => {
    expect(rememberedLabel(remembered, criteria)).toBe("CPU speed");
  });
  it("falls back to its own words for a weight whose criterion is not here", () => {
    expect(rememberedLabel({ ...remembered, criterionId: "gone" }, criteria)).toBe(
      "CPU speed: high importance",
    );
  });
  it("uses its own words for a must-have", () => {
    expect(rememberedLabel({ ...remembered, kind: "hard_rule", text: "16 GB RAM" }, criteria)).toBe(
      "16 GB RAM",
    );
  });
});

describe("useInterview: the session", () => {
  it("is never ready, and asks for nothing, when the session is missing", async () => {
    const { result } = renderInterview();
    await flush();
    expect(result.current.session).toBeNull();
    expect(result.current.ready).toBe(false);
    expect(fake.getCriteria).not.toHaveBeenCalled();
    expect(stored()).toBeNull();
  });

  it("restores a saved interview and does not load its criteria again", async () => {
    const { result } = await open({ phase: "criteria-ready", criteria, fallback: true });
    expect(result.current.ready).toBe(true);
    expect(result.current.state).toMatchObject({
      phase: "criteria-ready",
      criteria,
      fallback: true,
    });
    expect(fake.getCriteria).not.toHaveBeenCalled();
    expect(fake.turn).not.toHaveBeenCalled();
  });
});

describe("useInterview: loading the criteria", () => {
  it("loads them for the session's brief and saves the result to the session", async () => {
    fake.getCriteria.mockResolvedValue({ criteria, fallback: false } satisfies CriteriaResult);
    const { result } = await open();
    expect(fake.getCriteria).toHaveBeenCalledWith(brief, SID);
    expect(result.current.state).toMatchObject({ phase: "criteria-ready", criteria });
    expect(stored()?.interview).toMatchObject({ phase: "criteria-ready", criteria });
  });

  it("shows the service's own message when loading fails", async () => {
    fake.getCriteria.mockRejectedValue(new Error("The criteria service is down."));
    const { result } = await open();
    expect(result.current.state).toMatchObject({
      phase: "criteria-error",
      error: "The criteria service is down.",
    });
  });

  it("shows a plain message when the failure is not an Error", async () => {
    fake.getCriteria.mockRejectedValue("nope");
    const { result } = await open();
    expect(result.current.state.error).toBe("We couldn't load the criteria.");
  });

  it("gives up after the time limit", async () => {
    fake.getCriteria.mockReturnValue(new Promise(() => {}));
    const { result } = await open();
    await advance(11_999);
    expect(result.current.state.phase).toBe("loading-criteria");
    await advance(1);
    expect(result.current.state).toMatchObject({
      phase: "criteria-error",
      error: "This is taking too long. Please try again.",
    });
  });

  it("tries again, and ignores the answer of the attempt it replaced", async () => {
    const first = deferred<CriteriaResult>();
    const second = deferred<CriteriaResult>();
    fake.getCriteria.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    const { result } = await open();
    act(() => result.current.retryCriteria());
    await flush();
    expect(fake.getCriteria).toHaveBeenCalledTimes(2);
    second.resolve({ criteria, fallback: false });
    await flush();
    first.resolve({ criteria: [criteria[1] as Criterion], fallback: true });
    await flush();
    expect(result.current.state).toMatchObject({
      phase: "criteria-ready",
      criteria,
      fallback: false,
    });
  });

  it("ignores a failure from the attempt it replaced", async () => {
    const first = deferred<CriteriaResult>();
    fake.getCriteria
      .mockReturnValueOnce(first.promise)
      .mockResolvedValueOnce({ criteria, fallback: false });
    const { result } = await open();
    act(() => result.current.retryCriteria());
    await flush();
    first.reject(new Error("late failure"));
    await flush();
    expect(result.current.state).toMatchObject({ phase: "criteria-ready", error: null });
  });
});

describe("useInterview: turns", () => {
  const ready = { phase: "criteria-ready" as const, criteria };

  it("starts the interview with the session's brief, and shows 'thinking' only after 400 ms", async () => {
    const answer = deferred<TurnResult>();
    fake.turn.mockReturnValue(answer.promise);
    const { result } = await open(ready);
    act(() => result.current.dispatch({ type: "START" }));
    await flush();
    const input = fake.turn.mock.calls[0]?.[0] as TurnInput;
    expect(input).toEqual({ sessionId: SID, brief, criteria, answers: {}, turn: undefined });
    await advance(THINKING_DELAY_MS - 1);
    expect(result.current.thinking).toBe(false);
    await advance(1);
    expect(result.current.thinking).toBe(true);
    answer.resolve(turnResult("cpu"));
    await flush();
    expect(result.current.thinking).toBe(false);
    expect(result.current.state).toMatchObject({ phase: "asking", step: { criterionId: "cpu" } });
  });

  it("sends the shopper's reply as the turn", async () => {
    fake.turn
      .mockResolvedValueOnce(turnResult("cpu"))
      .mockResolvedValueOnce(turnResult("battery", { cpu: { status: "answered", value: "High" } }));
    const { result } = await open(ready);
    act(() => result.current.dispatch({ type: "START" }));
    await flush();
    act(() => result.current.dispatch({ type: "SEND", text: "High" }));
    await flush();
    expect((fake.turn.mock.calls[1]?.[0] as TurnInput).turn).toEqual({
      criterionId: "cpu",
      text: "High",
      revise: false,
    });
    expect(result.current.state).toMatchObject({
      phase: "asking",
      step: { criterionId: "battery" },
      answers: { cpu: { status: "answered", value: "High" } },
    });
  });

  it("shows the service's message when a turn fails", async () => {
    fake.turn.mockRejectedValue(new Error("The interview is busy."));
    const { result } = await open(ready);
    act(() => result.current.dispatch({ type: "START" }));
    await flush();
    expect(result.current.state).toMatchObject({ phase: "error", error: "The interview is busy." });
    expect(result.current.thinking).toBe(false);
  });

  it("shows a plain message when a turn fails with something not an Error", async () => {
    fake.turn.mockRejectedValue({ reason: "?" });
    const { result } = await open(ready);
    act(() => result.current.dispatch({ type: "START" }));
    await flush();
    expect(result.current.state.error).toBe("Something went wrong.");
  });

  it("keeps the answer and says so when a turn passes 12 s", async () => {
    fake.turn.mockReturnValue(new Promise(() => {}));
    const { result } = await open(ready);
    act(() => result.current.dispatch({ type: "START" }));
    await flush();
    await advance(12_000);
    expect(result.current.state).toMatchObject({
      phase: "error",
      error: "This is taking longer than expected. Your answer is kept — try again.",
    });
  });

  it("ignores the answer and the failure of a turn that was replaced", async () => {
    const stale = deferred<TurnResult>();
    const staleFail = deferred<TurnResult>();
    fake.turn
      .mockReturnValueOnce(stale.promise)
      .mockReturnValueOnce(staleFail.promise)
      .mockResolvedValueOnce(turnResult("battery"));
    const { result } = await open(ready);
    act(() => result.current.dispatch({ type: "START" }));
    await flush();
    act(() => result.current.dispatch({ type: "RESTORE", state: { requestId: 10 } }));
    await flush();
    act(() => result.current.dispatch({ type: "RESTORE", state: { requestId: 11 } }));
    await flush();
    expect(fake.turn).toHaveBeenCalledTimes(3);
    stale.resolve(turnResult("cpu"));
    staleFail.reject(new Error("late failure"));
    await flush();
    expect(result.current.state).toMatchObject({
      phase: "asking",
      step: { criterionId: "battery" },
      error: null,
    });
  });
});

describe("useInterview: forgetting a remembered preference", () => {
  const asking = {
    phase: "asking" as const,
    criteria,
    step: question("battery"),
    remembered: [remembered],
  };

  it("forgets it for the session, then from memory, and names it by its criterion", async () => {
    fake.forget.mockResolvedValue(turnResult("cpu"));
    fake.memoryForget.mockResolvedValue(undefined);
    const { result } = await open(asking);
    act(() => result.current.dispatch({ type: "FORGET", preferenceId: "pref_cpu" }));
    await flush();
    expect(fake.turn).not.toHaveBeenCalled();
    expect(fake.forget).toHaveBeenCalledWith(
      expect.objectContaining({ sessionId: SID, brief }),
      "pref_cpu",
    );
    expect(fake.memoryForget).toHaveBeenCalledWith("pref_cpu");
    expect(result.current.state).toMatchObject({
      phase: "asking",
      step: { criterionId: "cpu" },
      notice: "Forgotten: CPU speed. We won't use it again.",
    });
  });

  it("allows the forget and the delete 12 s each before saying so", async () => {
    fake.forget.mockReturnValue(new Promise(() => {}));
    const { result } = await open(asking);
    act(() => result.current.dispatch({ type: "FORGET", preferenceId: "pref_cpu" }));
    await flush();
    await advance(12_000);
    expect(result.current.state.phase).toBe("sending");
    await advance(12_000);
    expect(result.current.state).toMatchObject({
      phase: "error",
      error: "This is taking longer than expected. Please try again.",
    });
  });
});
