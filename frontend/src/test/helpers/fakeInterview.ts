/**
 * A stand-in for useInterview (src/lib/interview/useInterview.ts), for the pages that read one interview: the
 * criteria, questions and brief pages (US-32). The test sets what the hook returns (the session, whether it has
 * been read, the interview's state, "thinking") and changes it mid-test, as the real hook would after a reply; the
 * page draws again. What the page dispatches, and its retries, are recorded. No service, storage or timer.
 *
 * A test file puts it in place with:
 *   vi.mock("@/lib/interview/useInterview", async () => (await import("./helpers/fakeInterview")).interviewModule);
 */
import { useSyncExternalStore } from "react";
import { vi } from "vitest";
import {
  initialInterview,
  type InterviewAction,
  type InterviewState,
} from "@/lib/interview/reducer";
import type { Criterion, Step } from "@/lib/interview/types";
import type { Brief } from "@/lib/request/types";
import type { Session } from "@/lib/session/store";

export const SESSION_ID = "sess_0123456789abcdef01234567";

export const brief: Brief = {
  product: "Laptop",
  usedFor: "coding",
  budget: null,
  region: "IN",
  mustHaves: [],
  exclusions: [],
  source: "model",
};

export const criteria: Criterion[] = [
  { id: "cpu", title: "CPU speed", definition: "How fast it runs your code." },
  {
    id: "price",
    title: "Price",
    definition: "What you pay.",
    lowerIsBetter: true,
    valueForMoney: true,
  },
  { id: "battery", title: "Battery life", definition: "Hours away from a plug." },
];

/** A question step for one criterion, with the usual quick replies. */
export function questionStep(criterionId: string, overrides: Partial<Step> = {}): Step {
  const title = criteria.find((c) => c.id === criterionId)?.title ?? criterionId;
  return {
    kind: "question",
    criterionId,
    questionId: `q_${criterionId}`,
    question: `${title}: how much does it matter to you?`,
    note: null,
    why: null,
    replies: ["Low", "Medium", "High"],
    terms: [],
    ...overrides,
  };
}

export const finishedStep: Step = {
  kind: "finished",
  criterionId: null,
  question: null,
  note: "That's everything we need.",
  why: null,
  replies: [],
  terms: [],
};

/** An interview state: the initial one with criteria loaded, then the overrides. */
export function stateWith(overrides: Partial<InterviewState> = {}): InterviewState {
  return { ...initialInterview, phase: "criteria-ready", criteria, ...overrides };
}

interface HookValue {
  session: Session | null | undefined;
  ready: boolean;
  state: InterviewState;
  thinking: boolean;
}

let value: HookValue = {
  session: undefined,
  ready: false,
  state: initialInterview,
  thinking: false,
};
const listeners = new Set<() => void>();

export const fakeInterview = {
  dispatch: vi.fn((_action: InterviewAction) => {}),
  retryCriteria: vi.fn(() => {}),
  /** The session IDs the page asked for. */
  askedFor: [] as string[],
  get value() {
    return value;
  },
  /** What the hook returns from now on; the page draws again. */
  set(next: Partial<HookValue>) {
    value = { ...value, ...next };
    listeners.forEach((l) => l());
  },
  /** A read session with this interview state. */
  open(state: Partial<InterviewState> = {}, thinking = false) {
    fakeInterview.set({
      session: { id: SESSION_ID, brief },
      ready: true,
      state: stateWith(state),
      thinking,
    });
  },
  reset() {
    value = { session: undefined, ready: false, state: initialInterview, thinking: false };
    fakeInterview.dispatch.mockClear();
    fakeInterview.retryCriteria.mockClear();
    fakeInterview.askedFor = [];
  },
};

function useFakeInterview(sessionId: string) {
  fakeInterview.askedFor.push(sessionId);
  const current = useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => void listeners.delete(l);
    },
    () => value,
  );
  return {
    ...current,
    dispatch: fakeInterview.dispatch,
    retryCriteria: fakeInterview.retryCriteria,
  };
}

/** The module the tests put in place of @/lib/interview/useInterview. */
export const interviewModule = { useInterview: useFakeInterview };
