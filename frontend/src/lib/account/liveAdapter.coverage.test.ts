/**
 * The live account and memory adapters' remaining cases: an answer's empty fields stay empty (null), every kind of
 * failure becomes the screen's own error, and a held forget never sends for an id that can't be anyone's.
 */
import { describe, expect, it, vi } from "vitest";
import preferenceList from "@contracts/examples/preference_list.json";
import preferenceExport from "@contracts/examples/preference_export.json";
import { ApiError, MESSAGES, type ApiClient, type BearerSource } from "@/lib/api/client";
import { fakeBackend, json } from "@/test/helpers/fakeBackend";
import { fakeBearer } from "@/test/helpers/fakeAuth";
import type { PreferenceExport } from "@/types/contracts/PreferenceExport";
import type { PreferenceItem } from "@/types/contracts/PreferenceItem";
import {
  createLiveAccountService,
  createLiveMemoryService,
  exportText,
  itemOf,
} from "./liveAdapter";
import { MEMORY_MESSAGES, MemoryError } from "./memory";
import { ACCOUNT_MESSAGES, AccountError } from "./types";

const WEIGHT_ID = "3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e6f";
const RULE_ID = "4d5e6f7a-8b9c-4d0e-9f1a-2b3c4d5e6f7a";
const weightItem = preferenceList.items.find((i) => i.id === WEIGHT_ID)! as PreferenceItem;
const ruleItem = preferenceList.items.find((i) => i.id === RULE_ID)! as PreferenceItem;

/** A client whose every call fails with `error`. */
function failingClient(error: unknown): ApiClient {
  const fail = () => Promise.reject(error);
  return {
    get: vi.fn(fail),
    post: vi.fn(fail),
    put: vi.fn(fail),
    postWithHeaders: vi.fn(fail),
    patch: vi.fn(fail),
    delete: vi.fn(fail),
  } as unknown as ApiClient;
}

async function caught<E>(promise: Promise<unknown>): Promise<E> {
  try {
    await promise;
  } catch (e) {
    return e as E;
  }
  throw new Error("it didn't fail");
}

describe("the live account service", () => {
  it("a signed-in shopper with no name has a null name", async () => {
    const backend = fakeBackend(() =>
      json(200, {
        signed_in: true,
        user_id: "6f1c2b8e-3d4a-4f5b-9c7d-2e1a0b9c8d7e",
        display_name: null,
      }),
    );
    const me = await createLiveAccountService(backend.client).me();
    expect(me).toEqual({ signedIn: true, displayName: null });
  });

  it("a saved search with no category and no best match keeps both empty", async () => {
    const backend = fakeBackend(() =>
      json(200, {
        items: [
          {
            id: "0b8a7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
            created_at: "2026-10-05T10:00:00Z",
            request_text: "Something for my desk",
            category: null,
            top_product: null,
          },
        ],
        next_cursor: null,
      }),
    );
    const page = await createLiveAccountService(backend.client).searches(null);
    expect(page.items[0]).toMatchObject({ category: null, topProduct: null });
    expect(page.nextCursor).toBeNull();
  });

  it("passes on an AccountError as it is", async () => {
    const own = new AccountError("unavailable");
    const service = createLiveAccountService(failingClient(own));
    expect(await caught(service.me())).toBe(own);
  });

  it("anything that isn't an API error is unknown, in our own words", async () => {
    const service = createLiveAccountService(failingClient(new TypeError("x is undefined")));
    const e = await caught<AccountError>(service.searches(null));
    expect(e).toBeInstanceOf(AccountError);
    expect(e.kind).toBe("unknown");
    expect(e.message).toBe(ACCOUNT_MESSAGES.unknown);
  });
});

describe("the live memory service's errors", () => {
  it("passes on a MemoryError as it is", async () => {
    const own = new MemoryError("changed");
    const service = createLiveMemoryService(failingClient(own));
    expect(await caught(service.list())).toBe(own);
  });

  it("anything that isn't an API error is unknown, in our own words", async () => {
    const service = createLiveMemoryService(failingClient(new TypeError("boom")));
    const e = await caught<MemoryError>(service.download());
    expect(e).toBeInstanceOf(MemoryError);
    expect(e).toMatchObject({ kind: "unknown", message: MEMORY_MESSAGES.unknown });
  });

  it("a lost connection or a time-out is the network", async () => {
    for (const kind of ["network", "timeout"] as const) {
      const service = createLiveMemoryService(failingClient(new ApiError(kind, MESSAGES[kind])));
      expect(await caught<MemoryError>(service.list())).toMatchObject({
        kind: "network",
        message: MEMORY_MESSAGES.network,
      });
    }
  });

  it("an answer that broke its contract says so; any other failure is unknown, never the server's words", async () => {
    const bad = createLiveMemoryService(
      failingClient(new ApiError("bad_response", MESSAGES.badResponse, 200)),
    );
    expect(await caught<MemoryError>(bad.list())).toMatchObject({
      kind: "unknown",
      message: MESSAGES.badResponse,
    });
    const teapot = createLiveMemoryService(
      failingClient(new ApiError("invalid", "I'm a teapot", 418)),
    );
    expect(await caught<MemoryError>(teapot.list())).toMatchObject({
      kind: "unknown",
      message: MEMORY_MESSAGES.unknown,
    });
  });

  it("forgetting everything that fails says why", async () => {
    const backend = fakeBackend(() => json(503, { detail: "The memory is down." }));
    const e = await caught<MemoryError>(createLiveMemoryService(backend.client).forgetAll());
    expect(e).toMatchObject({ kind: "unavailable", message: MEMORY_MESSAGES.unavailable });
    expect(backend.calls[0]).toMatchObject({ method: "DELETE", path: "/api/me/preferences" });
  });
});

describe("a held forget", () => {
  it("a sign-in that can't be read sends as a guest's as the page goes", async () => {
    const seen: (string | undefined)[] = [];
    const bearer: BearerSource = {
      token: () => Promise.reject(new Error("storage blocked")),
      refreshed: async () => null,
    };
    const backend = fakeBackend((call) => {
      seen.push(call.headers["Authorization"]);
      return new Response(null, { status: 204 });
    }, fakeBearer("never-used").bearer);
    const held = createLiveMemoryService(backend.client, bearer).holdForget(WEIGHT_ID);
    await Promise.resolve();
    await Promise.resolve();
    held.sendAsPageGoes();
    await vi.waitFor(() => expect(backend.calls).toHaveLength(1));
    expect(seen).toEqual([undefined]); // token null: no header, and the source isn't asked again
  });

  it("never sends for an id that can't be anyone's, as the page goes", async () => {
    const backend = fakeBackend(() => new Response(null, { status: 204 }));
    const held = createLiveMemoryService(backend.client).holdForget("not-an-id");
    held.sendAsPageGoes();
    await Promise.resolve();
    expect(backend.calls).toEqual([]);
    expect(await caught<MemoryError>(held.send())).toMatchObject({ kind: "notFound" });
    expect(backend.calls).toEqual([]);
  });
});

describe("itemOf", () => {
  it("a weight with no number has a null weight", () => {
    expect(itemOf({ ...weightItem, weight: null }).weight).toBeNull();
  });

  it("a must-have with no rule has no on/off state", () => {
    expect(itemOf({ ...ruleItem, rule: null }).active).toBeNull();
  });
});

describe("exportText", () => {
  it("writes a rule with no unit as null", () => {
    const wire = preferenceExport as PreferenceExport;
    const withRule = wire.items.find((p) => p.rule)!;
    const noUnit: PreferenceExport = {
      ...wire,
      items: [{ ...withRule, rule: { ...withRule.rule!, unit: null } }],
    };
    const file = JSON.parse(exportText(noUnit)) as { items: { rule: { unit: unknown } }[] };
    expect(file.items[0]!.rule.unit).toBeNull();
  });
});
