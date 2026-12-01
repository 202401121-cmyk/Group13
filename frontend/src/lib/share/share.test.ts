/**
 * US-37 share links: the live adapter (POST and DELETE /api/me/searches/{id}/share with the owner's token, GET
 * /api/share/{token} with none, each answer checked with ajv), the mock with its links kept in this browser, and the
 * service that picks between them. A shared result maps to the results page's view with no search ID, nothing to
 * re-rank and nothing held back, and never anything private.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeBackend, json, scripted } from "@/test/helpers/fakeBackend";
import { fakeBearer } from "@/test/helpers/fakeAuth";
import { mockSavedSearches } from "@/lib/account/mockService";
import { resultCsv } from "@/lib/results/csv";
import sharedResult from "@/test/fixtures/shared_result.json";
import { createLiveShareService } from "./liveAdapter";
import {
  createMockShareService,
  MOCK_SHARED_NOTE,
  MOCK_SHARED_TOKEN,
  MOCK_SHARES_KEY,
  randomToken,
  SHARE_DAYS_MS,
} from "./mockService";
import { getShareService, setShareServiceForTests } from "./service";
import { SHARE_MESSAGES, SHARE_TOKEN, ShareError, sharedPath } from "./types";

const ID = "3f2a9c1e-8b7d-4e6f-a5c4-1d2e3f4a5b6c";
const TOKEN = "Ab3_-9xxxxxxxxxxxxxxxx";
const ORIGIN = "https://shopsense.example";
const LINK = {
  path: `/shared/${TOKEN}`,
  created_at: "2026-12-01T09:00:00Z",
  expires_at: "2026-12-31T09:00:00Z",
};

function live(owner: Parameters<typeof fakeBackend>[0], anyone = owner) {
  const o = fakeBackend(owner, fakeBearer("t1").bearer);
  const a = fakeBackend(anyone);
  return {
    service: createLiveShareService(o.client, a.client, () => ORIGIN),
    owner: o.calls,
    anyone: a.calls,
  };
}

describe("the live share service", () => {
  it("makes a link as the owner and gives its full address on this site", async () => {
    const { service, owner } = live(() => json(201, LINK));
    expect(await service.create(ID)).toEqual({
      url: `${ORIGIN}/shared/${TOKEN}`,
      expiresAt: Date.parse("2026-12-31T09:00:00Z"),
    });
    expect(owner[0]).toMatchObject({ method: "POST", path: `/api/me/searches/${ID}/share` });
    expect(owner[0]!.headers["Authorization"]).toBe("Bearer t1");
    expect(owner[0]!.body).toBeUndefined(); // nothing about the search goes with it
  });

  it("turns a link off as the owner", async () => {
    const { service, owner } = live(() => new Response(null, { status: 204 }));
    await service.revoke(ID);
    expect(owner[0]).toMatchObject({ method: "DELETE", path: `/api/me/searches/${ID}/share` });
    expect(owner[0]!.headers["Authorization"]).toBe("Bearer t1");
  });

  it("opens a link with no token, as anyone would, and shows it read-only", async () => {
    const { service, anyone, owner } = live(
      () => json(500, {}),
      () => json(200, sharedResult),
    );
    const shared = await service.open(TOKEN);
    expect(anyone[0]).toMatchObject({ method: "GET", path: `/api/share/${TOKEN}` });
    expect(anyone[0]!.headers["Authorization"]).toBeUndefined();
    expect(owner).toEqual([]);
    expect(shared.category).toBe("laptop");
    expect(shared.expiresAt).toBe(Date.parse(sharedResult.expires_at));
    expect(shared.finishedAt).toBe(Date.parse(sharedResult.finished_at));
    const r = shared.result;
    expect(r.products.map((p) => p.name)).toEqual([
      "Nova Book 14",
      "Kestrel Slim 15",
      "Orion Play 15",
    ]);
    expect(r.products.map((p) => p.rank)).toEqual([1, 1, 3]); // the first two are tied, as on the results page
    expect(r.products[0]!.score).toBe(sharedResult.ranked[0]!.score);
    expect(r.products[0]!.confidence).toBe(sharedResult.ranked[0]!.confidence);
    expect(r).toMatchObject({
      searchId: null,
      rerank: null,
      leftOut: [],
      couldntCheck: [],
      relaxation: null,
      saved: true,
      cachedAt: null,
      llmUnavailable: false,
      coverageNote: sharedResult.coverage_note,
    });
    // Each value keeps its claims and their sources; a Reddit quote stays withheld.
    const claims = r.products.flatMap((p) => p.criteria.flatMap((c) => c.claims ?? []));
    expect(claims.length).toBeGreaterThan(0);
    expect(claims.every((c) => c.source.url.startsWith("https://"))).toBe(true);
    const reddit = claims.filter((c) => c.source.typeLabel === "Reddit");
    expect(reddit.length).toBeGreaterThan(0);
    expect(reddit.every((c) => c.quote === null && c.quoteWithheld)).toBe(true);
    // A store's price keeps no word on the shopper's budget.
    expect(r.products.flatMap((p) => p.offers).every((o) => !("overBudget" in o))).toBe(true);
    expect(r.products[2]!.storeSearchUrl).toBe(sharedResult.no_offer["prd_orion_play_15"]);
    // No community's words travel in a shared result (D-53), so no card shows a split (US-42).
    expect(r.products.every((p) => p.community === null)).toBe(true);
    expect(resultCsv(r.products)).toContain('"Nova Book 14"');
  });

  it("a price claim's unit reaches the view for a number", async () => {
    const withUnit = structuredClone(sharedResult);
    const weight = withUnit.products[0]!.values.find((v) => v.criterion_key === "weight")!;
    weight.value = 1.4 as never;
    weight.score = null as never;
    const cited = withUnit.citations.find((c) => c.claim_id === weight.supporting_claim_ids[0])!;
    cited.unit = "kg" as never;
    const { service } = live(
      () => json(500, {}),
      () => json(200, withUnit),
    );
    const row = (await service.open(TOKEN)).result.products[0]!.criteria.find(
      (c) => c.criterionId === "weight",
    )!;
    expect(row).toMatchObject({ value: "1.4", unit: "kg" });
  });

  it("a search that named no kind of product has none", async () => {
    const { service } = live(
      () => json(500, {}),
      () => json(200, { ...sharedResult, category: null }),
    );
    expect((await service.open(TOKEN)).category).toBeNull();
  });

  it("names the criteria in words, with no rubric to take titles from", async () => {
    const { service } = live(
      () => json(500, {}),
      () => json(200, sharedResult),
    );
    const labels = (await service.open(TOKEN)).result.products[0]!.criteria.map((c) => c.label);
    expect(labels[0]).toBe("Cpu performance");
  });

  it.each([
    [401, "signedOut"],
    [404, "notFound"],
    [503, "unavailable"],
    [500, "unknown"],
  ])("making or turning off answers %i as %s", async (status, kind) => {
    const { service } = live(() => json(status, { detail: "x" }));
    await expect(service.create(ID)).rejects.toMatchObject({ kind });
    await expect(service.revoke(ID)).rejects.toMatchObject({ kind });
  });

  it.each([
    [404, "linkGone"],
    [503, "unavailable"],
  ])("opening answers %i as %s", async (status, kind) => {
    const { service } = live(
      () => json(500, {}),
      () => json(status, { detail: "x" }),
    );
    await expect(service.open(TOKEN)).rejects.toMatchObject({ kind });
  });

  it("an id or token that can't be real is refused without asking", async () => {
    const { service, owner, anyone } = live(() => json(201, LINK));
    await expect(service.create("../me")).rejects.toMatchObject({ kind: "notFound" });
    await expect(service.revoke("../me")).rejects.toMatchObject({ kind: "notFound" });
    await expect(service.open("short")).rejects.toMatchObject({ kind: "linkGone" });
    await expect(service.open(`${TOKEN}/../x`)).rejects.toMatchObject({ kind: "linkGone" });
    expect([...owner, ...anyone]).toEqual([]);
  });

  it("an answer that doesn't match its contract is refused", async () => {
    const { service } = live(
      () => json(201, { path: "/elsewhere", created_at: LINK.created_at }),
      () => json(200, { ...sharedResult, request: { raw_query: "x" } }),
    );
    await expect(service.create(ID)).rejects.toMatchObject({ kind: "unknown" });
    await expect(service.open(TOKEN)).rejects.toMatchObject({ kind: "unknown" });
  });

  it("a network failure, or something else, says so", async () => {
    const { service } = live(() => Promise.reject(new TypeError("offline")));
    await expect(service.create(ID)).rejects.toMatchObject({ kind: "network" });
    const odd = createLiveShareService(
      {
        post: () => Promise.reject(new Error("odd")),
      } as never,
      {} as never,
      () => ORIGIN,
    );
    await expect(odd.create(ID)).rejects.toEqual(new ShareError("unknown"));
    expect(SHARE_MESSAGES.unknown).toBe("Something went wrong. Please try again.");
  });

  it("a server error answers in our own words", async () => {
    const { service } = live(scripted(json(502, { detail: "Bad gateway" })));
    await expect(service.create(ID)).rejects.toMatchObject({
      kind: "unknown",
      message: SHARE_MESSAGES.unknown,
    });
  });
});

describe("the mock share service", () => {
  const first = mockSavedSearches()[0]!;
  beforeEach(() => localStorage.clear());

  it("makes a link that another tab opens, and turning it off stops it", async () => {
    const service = createMockShareService(0, () => ORIGIN);
    const link = await service.create(first.id);
    expect(link.url.startsWith(`${ORIGIN}/shared/`)).toBe(true);
    const token = link.url.slice(`${ORIGIN}/shared/`.length);
    expect(token).toMatch(SHARE_TOKEN);
    const shared = await createMockShareService(0).open(token); // a new service: as a new tab reads it
    expect(shared.category).toBe(first.category);
    expect(shared.result.products.length).toBeGreaterThan(0);
    // As the backend's shared result: read-only, with no explanations and nothing held back.
    expect(shared.result).toMatchObject({ rerank: null, searchId: null, leftOut: [], saved: true });
    expect(shared.result.products.every((p) => p.explanation === null)).toBe(true);
    await service.revoke(first.id);
    await expect(service.open(token)).rejects.toMatchObject({ kind: "linkGone" });
  });

  it("a new link turns the old one off", async () => {
    const service = createMockShareService(0, () => ORIGIN);
    const old = (await service.create(first.id)).url.split("/").at(-1)!;
    await service.create(first.id);
    await expect(service.open(old)).rejects.toMatchObject({ kind: "linkGone" });
    expect(Object.keys(JSON.parse(localStorage.getItem(MOCK_SHARES_KEY)!) as object)).toHaveLength(
      1,
    );
  });

  it("the demo link always opens; a made-up, malformed or expired one doesn't", async () => {
    const service = createMockShareService(0);
    const demo = await service.open(MOCK_SHARED_TOKEN);
    expect(demo.expiresAt).toBeGreaterThan(Date.now());
    expect(demo.result.coverageNote).toBe(MOCK_SHARED_NOTE);
    await expect(service.open("A".repeat(22))).rejects.toMatchObject({ kind: "linkGone" });
    await expect(service.open("nope")).rejects.toMatchObject({ kind: "linkGone" });
    localStorage.setItem(
      MOCK_SHARES_KEY,
      JSON.stringify({ ["B".repeat(22)]: { searchId: first.id, expiresAt: Date.now() - 1 } }),
    );
    await expect(service.open("B".repeat(22))).rejects.toMatchObject({ kind: "linkGone" });
  });

  it("someone else's search, or one that doesn't exist, is not found", async () => {
    const service = createMockShareService(0);
    await expect(service.create(ID)).rejects.toMatchObject({ kind: "notFound" });
    await expect(service.revoke(ID)).rejects.toMatchObject({ kind: "notFound" });
  });

  it("works for 30 days, and on this site by default", async () => {
    const before = Date.now();
    const link = await createMockShareService(0).create(first.id);
    expect(link.expiresAt).toBeGreaterThanOrEqual(before + SHARE_DAYS_MS);
    expect(link.url.startsWith(`${window.location.origin}${sharedPath("")}`)).toBe(true);
  });

  it("with storage off, a link can't be read back but nothing breaks", async () => {
    const get = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("off");
    });
    const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("off");
    });
    const service = createMockShareService(0, () => ORIGIN);
    const token = (await service.create(first.id)).url.split("/").at(-1)!;
    await expect(service.open(token)).rejects.toMatchObject({ kind: "linkGone" });
    get.mockRestore();
    set.mockRestore();
  });

  it("makes 128-bit tokens of 22 URL-safe characters", () => {
    const made = new Set(Array.from({ length: 100 }, randomToken));
    expect(made.size).toBe(100);
    for (const t of made) expect(t).toMatch(SHARE_TOKEN);
  });
});

describe("the share service", () => {
  afterEach(() => {
    setShareServiceForTests(null);
    vi.unstubAllEnvs();
    localStorage.clear();
  });

  it("is the mock unless live mode is on", async () => {
    const service = getShareService();
    expect(service.isMock).toBe(true);
    expect(getShareService()).toBe(service); // made once
    const first = mockSavedSearches()[0]!;
    const link = await service.create(first.id);
    const token = link.url.split("/").at(-1)!;
    expect((await service.open(token)).result.products.length).toBeGreaterThan(0);
    await service.revoke(first.id);
    await expect(service.open(token)).rejects.toMatchObject({ kind: "linkGone" });
  });

  it("is the live adapter in live mode", async () => {
    vi.stubEnv("VITE_API_MODE", "live");
    const service = getShareService();
    expect(service.isMock).toBe(false);
    await expect(service.open("short")).rejects.toMatchObject({ kind: "linkGone" });
    await expect(service.create("../me")).rejects.toMatchObject({ kind: "notFound" });
  });

  it("can be replaced in tests", () => {
    const fake = { isMock: true } as never;
    setShareServiceForTests(fake);
    expect(getShareService()).toBe(fake);
  });
});
