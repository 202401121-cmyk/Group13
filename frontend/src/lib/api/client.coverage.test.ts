/**
 * The API client's remaining cases: with no fetch given it uses the browser's own, and a 4xx whose `detail` isn't a
 * usable sentence (missing, empty or too long) shows our own words instead.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, MESSAGES, createApiClient } from "./client";

const BASE = "http://backend.test";
const opts = { timeoutMs: 1_000 };

function answering(status: number, body: unknown) {
  return createApiClient(
    BASE,
    async () =>
      new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      }),
  );
}

async function failure(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (e) {
    expect(e).toBeInstanceOf(ApiError);
    return e as ApiError;
  }
  throw new Error("it didn't fail");
}

afterEach(() => vi.unstubAllGlobals());

describe("createApiClient", () => {
  it("uses the browser's fetch when none is given", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);
    expect(await createApiClient(BASE).get("/api/health", opts)).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect((fetchMock.mock.calls[0] as unknown as [string])[0]).toBe(`${BASE}/api/health`);
  });
});

describe("a 4xx without a usable sentence", () => {
  it("409 with no detail is a conflict in our own words", async () => {
    const e = await failure(answering(409, {}).post("/x", {}, opts));
    expect(e).toMatchObject({ kind: "conflict", message: MESSAGES.other, status: 409 });
  });

  it("422 with an empty detail is invalid in our own words", async () => {
    const e = await failure(answering(422, { detail: "" }).post("/x", {}, opts));
    expect(e).toMatchObject({ kind: "invalid", message: MESSAGES.other, status: 422 });
  });

  it("a detail over 300 characters is never shown", async () => {
    const e = await failure(answering(409, { detail: "x".repeat(301) }).post("/x", {}, opts));
    expect(e.message).toBe(MESSAGES.other);
    const fits = await failure(answering(409, { detail: "y".repeat(300) }).post("/x", {}, opts));
    expect(fits.message).toBe("y".repeat(300));
  });

  it("a detail that isn't a string is never shown", async () => {
    const e = await failure(answering(422, { detail: [{ loc: ["body"] }] }).post("/x", {}, opts));
    expect(e.message).toBe(MESSAGES.other);
  });

  it("any other 4xx is invalid: its sentence if it sends one, else ours", async () => {
    const plain = await failure(answering(400, {}).get("/x", opts));
    expect(plain).toMatchObject({ kind: "invalid", message: MESSAGES.other, status: 400 });
    // 429 has its own kind since US-47 ("limited"), so a 403 stands for the other 4xx here.
    const said = await failure(answering(403, { detail: "Not allowed." }).get("/x", opts));
    expect(said).toMatchObject({ kind: "invalid", message: "Not allowed.", status: 403 });
  });
});
