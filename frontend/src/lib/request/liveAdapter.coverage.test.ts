import { describe, expect, it } from "vitest";
import intentExample from "@contracts/examples/intent.json";
import { MESSAGES } from "@/lib/api/client";
import type { Intent } from "@/types/contracts/Intent";
import { fakeBackend, json } from "@/test/helpers/fakeBackend";
import { briefFromIntent, createLiveRequestService, REGION_HELP } from "./liveAdapter";
import type { Brief } from "./types";

const SID = "sess_0123456789abcdef01234567";
const intent = intentExample as Intent;
const previous = briefFromIntent(intent);

function save(next: Brief, before: Brief | null = previous) {
  const backend = fakeBackend(() => json(200, intent));
  const result = createLiveRequestService(backend.client).saveBrief(next, {
    sessionId: SID,
    previous: before,
  });
  return { result, calls: backend.calls };
}

describe("intent -> brief: no budget", () => {
  it("shows no budget when the intent has none", () => {
    expect(briefFromIntent({ ...intent, budget: null }).budget).toBeNull();
  });
});

describe("saveBrief: the fields a shopper clears or renames", () => {
  it("sends a cleared use as null, not as blank text", async () => {
    const { result, calls } = save({ ...previous, usedFor: "   " });
    await result;
    expect(calls[0]?.body).toEqual({ changes: { use_case: null } });
  });

  it("sends a removed use as null", async () => {
    const { result, calls } = save({ ...previous, usedFor: null });
    await result;
    expect(calls[0]?.body).toEqual({ changes: { use_case: null } });
  });

  it("sends a removed budget as null", async () => {
    const { result, calls } = save({ ...previous, budget: null });
    await result;
    expect(calls[0]?.body).toEqual({ changes: { budget: null } });
  });

  it("sends a budget with neither amount as null", async () => {
    const { result, calls } = save({ ...previous, budget: { min: null, max: null } });
    await result;
    expect(calls[0]?.body).toEqual({ changes: { budget: null } });
  });

  it("sends a minimum-only budget in rupees", async () => {
    const { result, calls } = save({ ...previous, budget: { min: 20000, max: null } });
    await result;
    expect(calls[0]?.body).toEqual({
      changes: { budget: { min: { amount: 20000, currency: "INR" }, max: null } },
    });
  });

  it("turns the region's shown name back into its code", async () => {
    const { result, calls } = save(
      { ...previous, region: " india " },
      { ...previous, region: "US" },
    );
    await result;
    expect(calls[0]?.body).toEqual({ changes: { region: "IN" } });
  });

  it("takes 'global' as the GLOBAL region", async () => {
    const { result, calls } = save({ ...previous, region: "Global" });
    await result;
    expect(calls[0]?.body).toEqual({ changes: { region: "GLOBAL" } });
  });

  it("refuses a cleared region, and sends nothing", async () => {
    const { result, calls } = save({ ...previous, region: null });
    await expect(result).rejects.toMatchObject({ kind: "invalid", message: REGION_HELP });
    expect(calls).toHaveLength(0);
  });

  it("refuses to save without the brief it replaces, and sends nothing", async () => {
    const { result, calls } = save({ ...previous, usedFor: "gaming" }, null);
    await expect(result).rejects.toMatchObject({ kind: "invalid", message: MESSAGES.other });
    expect(calls).toHaveLength(0);
  });
});
