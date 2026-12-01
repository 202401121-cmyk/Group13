import { afterEach, describe, expect, it, vi } from "vitest";
import { MESSAGES } from "@/lib/api/client";
import type { Brief } from "@/lib/request/types";
import type { InterviewService, RubricSeed, TurnInput } from "./types";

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

afterEach(() => {
  vi.doUnmock("./liveAdapter");
  vi.unstubAllEnvs();
  vi.useRealTimers();
  vi.resetModules();
});

async function freshService() {
  vi.resetModules();
  return (await import("./service")).getInterviewService;
}

/** A live adapter whose every method answers with its own name and the arguments it was given. */
function recordingAdapter(): InterviewService {
  const answer =
    (name: string) =>
    async (...args: unknown[]) =>
      ({ name, args }) as never;
  return {
    getCriteria: answer("getCriteria"),
    turn: answer("turn"),
    forget: answer("forget"),
    loadRubric: answer("loadRubric"),
    editRubric: answer("editRubric"),
    parseExclusions: answer("parseExclusions"),
  };
}

describe("getInterviewService in live mode", () => {
  it("hands every call to the live adapter, made once, for the configured backend", async () => {
    vi.stubEnv("VITE_API_MODE", "live");
    vi.stubEnv("VITE_API_BASE_URL", "http://backend.test");
    const made: unknown[] = [];
    vi.doMock("./liveAdapter", () => ({
      createLiveInterviewService: (client: unknown) => {
        made.push(client);
        return recordingAdapter();
      },
    }));
    const getInterviewService = await freshService();
    const svc = getInterviewService();
    expect(getInterviewService()).toBe(svc);
    const input: TurnInput = { brief, criteria: [], answers: {} };
    const seed: RubricSeed = { brief, items: [] };
    const edits = [{ kind: "set_weight" as const, key: "cpu", weight: 5 }];
    expect(await svc.getCriteria(brief, SID)).toEqual({
      name: "getCriteria",
      args: [brief, SID],
    });
    expect(await svc.turn(input)).toEqual({ name: "turn", args: [input] });
    expect(await svc.forget(input, "pref_1")).toEqual({ name: "forget", args: [input, "pref_1"] });
    expect(await svc.loadRubric(SID, seed)).toEqual({ name: "loadRubric", args: [SID, seed] });
    expect(await svc.editRubric(SID, edits)).toEqual({ name: "editRubric", args: [SID, edits] });
    expect(await svc.parseExclusions("no Zenith")).toEqual({
      name: "parseExclusions",
      args: ["no Zenith"],
    });
    expect(made).toHaveLength(1);
  });

  it("reports a live adapter that fails to load as the network failing, and loads it again on the next call", async () => {
    vi.stubEnv("VITE_API_MODE", "live");
    let loads = 0;
    vi.doMock("./liveAdapter", () => {
      loads += 1;
      if (loads === 1) throw new Error("chunk failed to load"); // the load the first call waits for
      return { createLiveInterviewService: () => recordingAdapter() };
    });
    const svc = (await freshService())();
    const input: TurnInput = { brief, criteria: [], answers: {} };
    const failed = await svc.turn(input).catch((e: unknown) => e);
    expect(failed).toMatchObject({ name: "ApiError", kind: "network", message: MESSAGES.network });
    expect(await svc.turn(input)).toEqual({ name: "turn", args: [input] });
    expect(loads).toBe(2);
  });
});

describe("getInterviewService in mock mode", () => {
  it("answers from the mock, with no backend", async () => {
    vi.stubEnv("VITE_API_MODE", "mock");
    vi.useFakeTimers();
    const getInterviewService = await freshService();
    const svc = getInterviewService();
    expect(getInterviewService()).toBe(svc);
    const pending = svc.getCriteria(brief);
    await vi.advanceTimersByTimeAsync(600);
    const r = await pending;
    expect(r.criteria.length).toBeGreaterThan(0);
    expect(r.criteria.map((c) => c.title)).toContain("Battery life");
  });
});
