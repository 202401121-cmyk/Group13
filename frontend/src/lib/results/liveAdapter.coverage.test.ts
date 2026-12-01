/**
 * The live research adapter's less common inputs (US-12, US-23, S4-30): values of every kind, sources with no name,
 * prices a source gave as something other than a price, results with no decision or with products the result doesn't
 * describe, budgets with one end, a relaxation hint, evidence values, and a follower closing while an answer is on its
 * way. The backend and the streams are faked: no network.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import evidenceExample from "@contracts/examples/evidence_disputed.json";
import runDoneExample from "@contracts/examples/search_run_done.json";
import runRunningExample from "@contracts/examples/search_run_running.json";
import searchExample from "@contracts/examples/search_result.json";
import { MESSAGES } from "@/lib/api/client";
import { BASE, fakeBackend, json } from "@/test/helpers/fakeBackend";
import type { EvidenceResponse } from "@/types/contracts/EvidenceResponse";
import type { SearchResult } from "@/types/contracts/SearchResult";
import type { SearchRun } from "@/types/contracts/SearchRun";
import { createLiveResearchService, resultFromSearch, type EventSourceLike } from "./liveAdapter";
import type { ResearchInput } from "./types";

const example = searchExample as unknown as SearchResult;
const runDone = runDoneExample as unknown as SearchRun;
const runRunning = runRunningExample as unknown as SearchRun;
const SEARCH = runRunning.search_id;
const T0 = Date.parse(example.started_at);
const NOVA = "prd_nova_book_14";
const ORION = "prd_orion_play_15";
const AURORA = "prd_aurora_air_13";

const copy = (): SearchResult => structuredClone(example);
const valueOf = (r: SearchResult, productId: string, key: string) =>
  r.products.find((p) => p.product.id === productId)!.values.find((v) => v.criterion_key === key)!;

describe("resultFromSearch", () => {
  it("says a value in words: yes or no, a number, the source's text, a score, or nothing", () => {
    const r = copy();
    const set = (key: string, value: unknown, score: number | null) =>
      Object.assign(valueOf(r, NOVA, key), { value, score });
    set("cpu_performance", true, null);
    set("battery_life", false, null);
    set("keyboard_comfort", 14, null);
    set("display_quality", "OLED", null);
    set("weight", null, 7.5);
    set("build_durability", null, null);
    const nova = resultFromSearch(r, [], T0).products.find((p) => p.id === NOVA)!;
    expect(nova.criteria.slice(0, 6).map((c) => c.value)).toEqual([
      "Yes",
      "No",
      "14",
      "OLED",
      "7.5 / 10",
      null,
    ]);
  });

  it("names a source by its address when it has no site, community or title", () => {
    const r = copy();
    for (const s of r.sources) Object.assign(s, { site: null, community: null, title: "" });
    const claims = resultFromSearch(r, [], T0).products.flatMap((p) =>
      p.criteria.flatMap((c) => c.claims ?? []),
    );
    expect(claims.length).toBeGreaterThan(0);
    for (const c of claims) expect(c.source.name).toBe(c.source.url);
  });

  it("shows a source's price as it wrote it, and none when it is neither a number nor text", () => {
    const withPrice = (value: unknown) => {
      const r = copy();
      const orion = r.products.find((p) => p.product.id === ORION)!;
      const backing = orion.values.find((v) => v.supporting_claim_ids.length > 0)!;
      orion.values.push({
        ...backing,
        criterion_key: "price_inr",
        state: "known",
        value,
        score: null,
      } as never);
      return resultFromSearch(r, [], T0).products.find((p) => p.id === ORION)!.sourcedPrice;
    };
    expect(withPrice("about ₹60,000 ")).toMatchObject({ text: "about ₹60,000", state: "verified" });
    expect(withPrice(true)).toBeNull();
    expect(withPrice("   ")).toBeNull();
  });

  it("gives a reason on a criterion the rubric doesn't list, with no claims rather than another's", () => {
    const r = copy();
    r.decision!.ranked[0]!.contributions.push({
      criterion_key: "ram_gb",
      score: 10,
      normalized_weight: 0.5,
      contribution: 5,
      state: "known",
      basis: "opinion",
    } as never);
    const nova = resultFromSearch(r, [], T0).products.find((p) => p.id === NOVA)!;
    expect(nova.reasons![0]).toMatchObject({
      criterionId: "ram_gb",
      label: "Ram gb",
      points: 50,
      claims: [],
    });
  });

  it("with no decision ranks nothing, holds nothing back and has nothing to re-rank", () => {
    const r = { ...copy(), decision: null };
    const out = resultFromSearch(r, [], T0);
    expect(out.products).toEqual([]);
    expect(out.leftOut).toEqual([]);
    expect(out.couldntCheck).toEqual([]);
    expect(out.rerank).toBeNull();
    expect(out.relaxation).toBeNull();
  });

  it("names a product the result doesn't describe by its ID, ranked or held back", () => {
    const r = copy();
    r.products = r.products.filter((p) => p.product.id !== NOVA && p.product.id !== AURORA);
    const out = resultFromSearch(r, [], T0);
    expect(out.products.find((p) => p.id === NOVA)!.name).toBe(NOVA);
    expect(out.leftOut.find((p) => p.name === AURORA)).toBeDefined();
    expect(out.rerank!.others.find((p) => p.id === AURORA)!.name).toBe(AURORA);
  });

  it("keeps a budget with only a minimum, and none when the rubric has no budget", () => {
    const minOnly = copy();
    minOnly.request.rubric.budget = { min: { amount: 50000, currency: "INR" }, max: null };
    expect(resultFromSearch(minOnly, [], T0).rerank!.budget).toEqual({
      min: 50000,
      max: null,
      currency: "INR",
    });
    const none = copy();
    none.request.rubric.budget = null;
    expect(resultFromSearch(none, [], T0).rerank!.budget).toBeNull();
    const empty = copy();
    empty.request.rubric.budget = { min: null, max: null };
    expect(resultFromSearch(empty, [], T0).rerank!.budget).toBeNull();
  });

  it("reads a rule saved with no unit field as having no unit", () => {
    const r = copy();
    delete (r.request.rubric.hard_rules[0] as { unit?: unknown }).unit;
    expect(resultFromSearch(r, [], T0).rerank!.rules[0]!.unit).toBeNull();
  });

  it("names the shopper's words for the rule that held back the most products, or none when no rule matches", () => {
    const withHeld = (attributes: (string | null)[]) => {
      const r = copy();
      r.decision!.relaxation_hint = "Loosening one must-have may help.";
      r.decision!.filtered = attributes.map((rule_attribute, i) => ({
        product_id: `prd_held_${i}`,
        group: "filtered_out" as const,
        reasons: ["Held back"],
        rule_attribute,
      }));
      return resultFromSearch(r, [], T0).relaxation;
    };
    expect(withHeld(["price", "ram_gb", null, "ram_gb"])).toEqual({
      hint: "Loosening one must-have may help.",
      mustHave: "at least 16 GB RAM",
    });
    expect(withHeld(["price", null])).toEqual({
      hint: "Loosening one must-have may help.",
      mustHave: "",
    });
  });
});

/** A stream the test drives by hand. */
class Stream implements EventSourceLike {
  readyState = 1;
  private readonly listeners = new Map<string, ((e: { data?: unknown }) => void)[]>();
  addEventListener(type: string, listener: (e: { data?: unknown }) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }
  close() {
    this.readyState = 2;
  }
  fire(type: string, data?: unknown) {
    for (const l of this.listeners.get(type) ?? []) l(data === undefined ? {} : { data });
  }
}

const input: ResearchInput = {
  sessionId: `sess_${"a".repeat(24)}`,
  category: "laptop",
  rubric: [],
  mustHaves: [],
  exclusions: [],
};

type Handler = Parameters<typeof fakeBackend>[0];

function live(handler: Handler) {
  const { client, calls } = fakeBackend(handler);
  const streams: Stream[] = [];
  const svc = createLiveResearchService(client, {
    baseUrl: BASE,
    openStream: () => {
      const s = new Stream();
      streams.push(s);
      return s;
    },
  });
  const handlers = { onEvent: vi.fn(), onEnd: vi.fn(), onError: vi.fn() };
  return { svc, calls, streams, handlers };
}

/** An answer the test gives when it chooses, and a promise that settles once it has been asked for. */
function held() {
  let asked: () => void = () => {};
  let give: (r: Response) => void = () => {};
  const requested = new Promise<void>((resolve) => (asked = resolve));
  const handler: Handler = () => {
    asked();
    return new Promise<Response>((resolve) => (give = resolve));
  };
  return { handler, requested, give: (r: Response) => give(r) };
}

/** Lets every answer already given be read and acted on: the schemas loaded, then one turn of the event loop. */
async function settle() {
  await vi.dynamicImportSettled();
  await new Promise<void>((resolve) => setTimeout(resolve, 0));
}

const progress = (id: number) =>
  JSON.stringify({
    event_id: id,
    search_id: SEARCH,
    stage: "research",
    status: "started",
    at: "2026-10-03T10:00:00Z",
    message: "Looking for reviews.",
    sources_found: {},
  });

describe("following a run", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("an event whose data isn't text is unreadable", async () => {
    const { svc, streams, handlers } = live(() => json(200, runRunning));
    svc.follow(SEARCH, input, handlers);
    streams[0]!.fire("progress", { event_id: 1 });
    await vi.waitFor(() => expect(handlers.onError).toHaveBeenCalledTimes(1));
    expect(handlers.onError.mock.calls[0]![0]).toMatchObject({
      kind: "unknown",
      message: MESSAGES.badResponse,
    });
  });

  it("the final event's run stands when reading the run again says it is still going", async () => {
    const { svc, streams, handlers } = live(() => json(200, runRunning));
    svc.follow(SEARCH, input, handlers);
    streams[0]!.fire("run", JSON.stringify(runDone));
    await vi.waitFor(() => expect(handlers.onEnd).toHaveBeenCalledTimes(1));
    expect(handlers.onEnd.mock.calls[0]![0]).toMatchObject({ status: "done", searchId: SEARCH });
  });

  it("says nothing of events, or of the end, that come after it closed", async () => {
    const { svc, calls, streams, handlers } = live(() => json(200, runRunning));
    const close = svc.follow(SEARCH, input, handlers);
    streams[0]!.fire("progress", progress(1));
    await vi.waitFor(() => expect(handlers.onEvent).toHaveBeenCalledTimes(1));
    // Being checked when it closes: it closes just as the event is read, the check finishes, and nothing is said.
    const parse = JSON.parse;
    const read = vi.spyOn(JSON, "parse").mockImplementation((text: string, reviver?) => {
      if (text === progress(2)) close();
      return parse(text, reviver) as unknown;
    });
    streams[0]!.fire("progress", progress(2));
    await vi.waitFor(() => expect(read).toHaveBeenCalledWith(progress(2)));
    // Come after it closed: not even checked.
    streams[0]!.fire("progress", progress(3));
    streams[0]!.fire("run", JSON.stringify(runDone));
    await settle();
    expect(read).not.toHaveBeenCalledWith(progress(3));
    expect(read).not.toHaveBeenCalledWith(JSON.stringify(runDone));
    expect(handlers.onEvent).toHaveBeenCalledTimes(1);
    expect(handlers.onEnd).not.toHaveBeenCalled();
    expect(handlers.onError).not.toHaveBeenCalled();
    expect(calls).toEqual([]); // the run was never read
  });

  it("gives no end when it closed while the final run was being read", async () => {
    const answer = held();
    const { svc, calls, streams, handlers } = live(answer.handler);
    const close = svc.follow(SEARCH, input, handlers);
    streams[0]!.fire("run", JSON.stringify(runDone));
    await answer.requested;
    close();
    const response = json(200, runDone);
    answer.give(response);
    await vi.waitFor(() => expect(response.bodyUsed).toBe(true));
    await settle();
    expect(handlers.onEnd).not.toHaveBeenCalled();
    expect(handlers.onError).not.toHaveBeenCalled();
    expect(calls.map((c) => c.method)).toEqual(["GET"]); // the one read, and nothing after it
  });

  it("gives no error when it closed while a closed stream's run was being read", async () => {
    const answer = held();
    const { svc, calls, streams, handlers } = live(answer.handler);
    const close = svc.follow(SEARCH, input, handlers);
    streams[0]!.readyState = 2;
    streams[0]!.fire("error");
    await answer.requested;
    close();
    const response = json(422, { detail: "Not a run." });
    answer.give(response);
    await vi.waitFor(() => expect(response.bodyUsed).toBe(true));
    await settle();
    expect(handlers.onError).not.toHaveBeenCalled();
    expect(handlers.onEnd).not.toHaveBeenCalled();
    expect(calls.map((c) => c.method)).toEqual(["GET"]); // the one read, and nothing after it
  });
});

describe("reading and stopping a run", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("a queued run with no start time yet started now", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-01T09:00:00Z"));
    const queued = { ...runRunning, status: "queued", started_at: null, progress: [] };
    const { svc } = live(() => json(200, queued));
    await expect(svc.read(SEARCH, input)).resolves.toMatchObject({
      status: "running",
      startedAt: Date.parse("2026-11-01T09:00:00Z"),
      events: [],
    });
  });

  it("a stop answered for another search is unreadable", async () => {
    const other = { ...runRunning, search_id: `srch_${"0".repeat(24)}`, progress: [] };
    const { svc } = live(() => json(202, other));
    await expect(svc.cancel(SEARCH)).rejects.toMatchObject({
      kind: "unknown",
      message: MESSAGES.badResponse,
    });
  });
});

describe("where a value comes from", () => {
  it("gives each claim's value with its unit, a score out of 10, or nothing", async () => {
    const ev = structuredClone(evidenceExample) as unknown as EvidenceResponse;
    const [first, second] = ev.claims as [
      EvidenceResponse["claims"][number],
      EvidenceResponse["claims"][number],
    ];
    Object.assign(first, { value: 10, unit: "hours", score: null });
    Object.assign(second, { value: null, unit: null, score: 6 });
    ev.claims.push({ ...second, claim_id: "clm_ffffffffffffffff", score: null });
    const { svc } = live(() => json(200, ev));
    const view = await svc.evidence(ev.search_id, ev.product_id, ev.criterion_key, []);
    expect(view.from).toBe("route");
    expect(view.claims.map((c) => [c.claimId, c.valueText])).toEqual([
      [first.claim_id, "10 hours"],
      [second.claim_id, "6 / 10"],
      ["clm_ffffffffffffffff", null],
    ]);
  });
});
