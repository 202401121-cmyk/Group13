import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Brief } from "@/lib/request/types";
import { createMockRubric, parseMockExclusions } from "./mockRubric";
import type { RubricSeed } from "./types";

const SID = "sess_0123456789abcdef01234567";
const editsKey = `shopsense.rubric.edits.${SID}`;
const brief: Brief = {
  product: "Laptop",
  usedFor: "Coding",
  budget: null,
  region: "India",
  mustHaves: [],
  exclusions: [],
  source: "model",
};
const seed = (over: Partial<Brief> = {}): RubricSeed => ({
  brief: { ...brief, ...over },
  items: [],
});

beforeEach(() => {
  sessionStorage.clear();
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("parseMockExclusions", () => {
  it("reads a bare list with no trigger word", () => {
    expect(parseMockExclusions("Xiaomi, Realme")).toEqual({
      exclusions: [
        { kind: "brand", value: "Xiaomi", always: false },
        { kind: "brand", value: "Realme", always: false },
      ],
      notUnderstood: [],
    });
  });

  it("lists a leave-out named twice only once", () => {
    expect(parseMockExclusions("no Xiaomi, not xiaomi")).toEqual({
      exclusions: [{ kind: "brand", value: "Xiaomi", always: false }],
      notUnderstood: [],
    });
  });

  it("refuses empty text and text over 200 characters", () => {
    const refused = {
      kind: "invalid",
      message: "Please type what to leave out, in 200 characters or fewer.",
      status: 422,
    };
    expect(() => parseMockExclusions("   ")).toThrow(expect.objectContaining(refused));
    expect(() => parseMockExclusions("no " + "x".repeat(200))).toThrow(
      expect.objectContaining(refused),
    );
  });
});

describe("the mock rubric: what it starts from", () => {
  it("gives a must-have with no letters or digits the rule id 'rule'", async () => {
    const rubric = await createMockRubric(0).loadRubric(SID, seed({ mustHaves: ["!!!"] }));
    expect(rubric?.rules).toEqual([{ id: "rule", words: "!!!", active: true }]);
  });

  it("takes a request's leave-out it can't read as a brand", async () => {
    const rubric = await createMockRubric(0).loadRubric(SID, seed({ exclusions: ["Mystery Co"] }));
    expect(rubric?.exclusions).toEqual([{ kind: "brand", value: "Mystery Co", always: false }]);
  });

  it("ignores stored edits that are not a list", async () => {
    sessionStorage.setItem(editsKey, JSON.stringify({ kind: "add_exclusion" }));
    const rubric = await createMockRubric(0).loadRubric(SID, seed());
    expect(rubric).toEqual({ rules: [], weights: [], exclusions: [] });
  });

  it("ignores stored edits that are not JSON", async () => {
    sessionStorage.setItem(editsKey, "[not json");
    const rubric = await createMockRubric(0).loadRubric(SID, seed());
    expect(rubric).toEqual({ rules: [], weights: [], exclusions: [] });
  });
});

describe("the mock rubric: editing", () => {
  it("refuses an edit before the rubric was loaded, as the backend's 409", async () => {
    const edited = createMockRubric(300)
      .editRubric(SID, [
        { kind: "add_exclusion", exclusion: { kind: "brand", value: "Acme", always: false } },
      ])
      .catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(300);
    expect(await edited).toMatchObject({
      kind: "conflict",
      status: 409,
      message: "The interview hasn't started yet. Please start it first.",
    });
    expect(sessionStorage.getItem(editsKey)).toBeNull();
  });
});
