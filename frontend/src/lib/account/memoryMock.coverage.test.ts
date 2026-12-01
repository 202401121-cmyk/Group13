/**
 * The mock memory's remaining cases: storage that can't be read is the ordinary fixture, a signed-out shopper can't
 * change or delete anything, words must be 1 to 200 characters, and a held forget forgets.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { MemoryError } from "./memory";
import {
  createMockMemoryService,
  MOCK_MEMORY_KEY,
  mockRemembered,
  type MockMemoryState,
} from "./memoryMock";

const WEIGHT_ID = mockRemembered().find((r) => r.kind === "weight")!.id;
const RULE_ID = mockRemembered().find((r) => r.kind === "hard_rule")!.id;

function inState(state: MockMemoryState | null) {
  if (state) sessionStorage.setItem(MOCK_MEMORY_KEY, state);
  else sessionStorage.removeItem(MOCK_MEMORY_KEY);
  return createMockMemoryService(0);
}

async function caught(promise: Promise<unknown>): Promise<MemoryError> {
  try {
    await promise;
  } catch (e) {
    expect(e).toBeInstanceOf(MemoryError);
    return e as MemoryError;
  }
  throw new Error("it didn't fail");
}

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.removeItem(MOCK_MEMORY_KEY);
});

describe("the mock memory", () => {
  it("storage that can't be read gives the ordinary list", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage blocked");
    });
    const items = await createMockMemoryService(0).list();
    expect(items.map((i) => i.id)).toEqual(mockRemembered().map((r) => r.id));
  });

  it("signed out: an edit and an account delete are refused, and nothing changes", async () => {
    const service = inState("signed-out");
    expect((await caught(service.edit(WEIGHT_ID, { weight: 3 }))).kind).toBe("signedOut");
    expect((await caught(service.deleteAccount("delete"))).kind).toBe("signedOut");
    sessionStorage.removeItem(MOCK_MEMORY_KEY);
    const items = await service.list();
    expect(items.find((i) => i.id === WEIGHT_ID)!.weight).toBe(8);
    expect(items).toHaveLength(mockRemembered().length);
  });

  it("new words must be 1 to 200 characters once trimmed", async () => {
    const service = inState(null);
    for (const text of ["   ", "x".repeat(201)]) {
      const e = await caught(service.edit(WEIGHT_ID, { text }));
      expect(e).toMatchObject({ kind: "invalid", message: "Please use 1 to 200 characters." });
    }
    const ok = await service.edit(WEIGHT_ID, { text: ` ${"y".repeat(200)} ` });
    expect(ok.item.text).toBe("y".repeat(200));
  });

  it("an id that was never there is not found, and the list keeps everything", async () => {
    const service = inState(null);
    expect((await caught(service.forget("00000000-0000-4000-9000-999999999999"))).kind).toBe(
      "notFound",
    );
    expect(await service.list()).toHaveLength(mockRemembered().length);
  });

  it("gone, with everything already forgotten before the first list: nothing is held back as gone", async () => {
    const service = inState("gone");
    await service.forgetAll();
    expect(await service.list()).toEqual([]);
  });

  it("a held forget sends nothing until it is sent, then forgets", async () => {
    const service = inState(null);
    const held = service.holdForget(RULE_ID);
    expect((await service.list()).some((i) => i.id === RULE_ID)).toBe(true);
    await held.send();
    expect((await service.list()).some((i) => i.id === RULE_ID)).toBe(false);
  });

  it("a held forget sent as the page goes forgets, and a failure is swallowed", async () => {
    vi.useFakeTimers();
    try {
      const service = inState(null);
      service.holdForget(WEIGHT_ID).sendAsPageGoes();
      await vi.runAllTimersAsync();
      const after = service.list();
      await vi.runAllTimersAsync();
      expect((await after).some((i) => i.id === WEIGHT_ID)).toBe(false);

      sessionStorage.setItem(MOCK_MEMORY_KEY, "changes-fail");
      const unhandled = vi.fn();
      process.on("unhandledRejection", unhandled);
      service.holdForget(RULE_ID).sendAsPageGoes();
      await vi.runAllTimersAsync();
      process.off("unhandledRejection", unhandled);
      expect(unhandled).not.toHaveBeenCalled();
      sessionStorage.removeItem(MOCK_MEMORY_KEY);
      const left = service.list();
      await vi.runAllTimersAsync();
      expect((await left).some((i) => i.id === RULE_ID)).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });
});
