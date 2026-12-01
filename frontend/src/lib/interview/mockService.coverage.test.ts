import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Brief } from "@/lib/request/types";
import {
  CRITERIA_FIXTURES,
  MEMORY_PREFERENCES,
  createMockInterviewService,
  forgottenIn,
  rememberedViews,
  runTurn,
} from "./mockService";
import type { Criterion } from "./types";

const laptop = CRITERIA_FIXTURES["Laptop"] as Criterion[];
const brief: Brief = {
  product: "Laptop",
  usedFor: "Coding",
  budget: null,
  region: "India",
  mustHaves: [],
  exclusions: [],
  source: "model",
};
const SID = "sess_0123456789abcdef01234567";
const forgottenKey = `shopsense.interview.forgotten.${SID}`;

beforeEach(() => {
  sessionStorage.clear();
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("forgottenIn", () => {
  it("reads nothing from a stored value that is not a list", () => {
    sessionStorage.setItem(forgottenKey, JSON.stringify({ weight: true }));
    expect(forgottenIn(SID)).toEqual([]);
  });

  it("reads nothing from a stored value that is not JSON", () => {
    sessionStorage.setItem(forgottenKey, "{not json");
    expect(forgottenIn(SID)).toEqual([]);
  });
});

describe("rememberedViews", () => {
  it("shows a remembered answer with no words as its title alone", () => {
    expect(rememberedViews(laptop, { weight: { status: "remembered", value: null } })).toEqual([
      {
        preferenceId: MEMORY_PREFERENCES["weight"]?.id,
        kind: "weight",
        text: "Weight: ",
        criterionId: "weight",
        since: "2026-11-14",
      },
    ]);
  });
});

describe("runTurn", () => {
  it("refuses a reply to a question that is no longer in the interview", () => {
    expect(() =>
      runTurn({
        brief,
        criteria: laptop,
        answers: {},
        turn: { criterionId: "gone", text: "High", revise: false },
      }),
    ).toThrow("That question is no longer part of this interview.");
  });
});

describe("the mock interview service", () => {
  it("loads the product's criteria after its delay", async () => {
    const svc = createMockInterviewService(600);
    let loaded: unknown = null;
    void svc.getCriteria(brief).then((r) => {
      loaded = r;
    });
    await vi.advanceTimersByTimeAsync(599);
    expect(loaded).toBeNull();
    await vi.advanceTimersByTimeAsync(1);
    expect(loaded).toEqual({ criteria: laptop, fallback: false });
  });

  it("fails 'Test error' once, then loads it on the retry", async () => {
    const svc = createMockInterviewService(0);
    const test = { ...brief, product: "Test error" };
    const first = svc.getCriteria(test).catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(0);
    expect(await first).toEqual(new Error("We couldn't load the criteria."));
    const second = svc.getCriteria(test);
    await vi.advanceTimersByTimeAsync(0);
    await expect(second).resolves.toMatchObject({ fallback: true });
  });

  it("forgets a remembered answer without a session, storing nothing", async () => {
    const svc = createMockInterviewService(0);
    const input = {
      brief,
      criteria: laptop,
      answers: { weight: { status: "remembered" as const, value: "Very important" } },
    };
    const pending = svc.forget(input, MEMORY_PREFERENCES["weight"]?.id as string);
    await vi.advanceTimersByTimeAsync(0);
    const r = await pending;
    expect(r.answers["weight"]).toBeUndefined();
    expect(sessionStorage.length).toBe(0);
  });
});
