/**
 * The server entry (src/server.ts, US-32): it hands each request to TanStack Start's own handler, and turns a failure
 * into the app's own error page instead of a bare error. Start's handler and the error capture are stand-ins: the
 * real handler needs the built app, which only the real server has.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderErrorPage } from "@/lib/error-page";

const start = vi.hoisted(() => ({ fetch: vi.fn(), loads: 0 }));
const capture = vi.hoisted(() => ({ consumeLastCapturedError: vi.fn() }));

vi.mock("@tanstack/react-start/server-entry", () => {
  start.loads += 1;
  return { default: { fetch: start.fetch } };
});
vi.mock("@/lib/error-capture", () => capture);

const request = new Request("https://shopsense.example/research");
const env = { region: "test" };
const ctx = { waitUntil: () => {} };
const json = (body: string, status = 500) =>
  new Response(body, { status, headers: { "content-type": "application/json" } });
const H3_SWALLOWED = JSON.stringify({ status: 500, unhandled: true, message: "HTTPError" });

let logged: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  logged = vi.spyOn(console, "error").mockImplementation(() => {});
  start.fetch.mockReset();
  capture.consumeLastCapturedError.mockReset();
});
afterEach(() => logged.mockRestore());

async function server() {
  return (await import("@/server")).default;
}

async function expectErrorPage(response: Response) {
  expect(response.status).toBe(500);
  expect(response.headers.get("content-type")).toBe("text/html; charset=utf-8");
  expect(await response.text()).toBe(renderErrorPage());
}

describe("the server entry", () => {
  it("hands the request, env and context to Start, and returns its answer as it is", async () => {
    const page = new Response("<html>a page</html>", { status: 200 });
    start.fetch.mockResolvedValue(page);
    const answer = await (await server()).fetch(request, env, ctx);
    expect(start.fetch).toHaveBeenCalledWith(request, env, ctx);
    expect(answer).toBe(page);
    expect(logged).not.toHaveBeenCalled();
  });

  it("passes every request to Start's handler", async () => {
    start.fetch.mockResolvedValue(new Response("ok"));
    const entry = await server();
    await entry.fetch(request, env, ctx);
    await entry.fetch(request, env, ctx);
    expect(start.fetch).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["a 4xx", () => json(H3_SWALLOWED, 404)],
    [
      "a 500 page in HTML",
      () =>
        new Response("<h1>down</h1>", { status: 500, headers: { "content-type": "text/html" } }),
    ],
    [
      "a 500 with no content type",
      () => new Response(new TextEncoder().encode(H3_SWALLOWED), { status: 500 }),
    ],
    ["a 500 with JSON of its own", () => json(JSON.stringify({ error: "quota" }))],
    ["a 500 whose body isn't JSON", () => json("{oops")],
    ["a 500 that is unhandled but no HTTPError", () => json('{"unhandled":true,"message":"x"}')],
  ])("passes %s through untouched", async (_, make) => {
    const original = make();
    start.fetch.mockResolvedValue(original);
    const answer = await (await server()).fetch(request, env, ctx);
    expect(answer).toBe(original);
    expect(logged).not.toHaveBeenCalled();
  });

  it("turns h3's swallowed render error into the error page, logging the error it captured", async () => {
    const cause = new Error("render failed");
    capture.consumeLastCapturedError.mockReturnValue(cause);
    start.fetch.mockResolvedValue(json(H3_SWALLOWED));
    await expectErrorPage(await (await server()).fetch(request, env, ctx));
    expect(logged).toHaveBeenCalledWith(cause);
  });

  it("logs h3's own body when no error was captured", async () => {
    capture.consumeLastCapturedError.mockReturnValue(undefined);
    start.fetch.mockResolvedValue(json(H3_SWALLOWED));
    await expectErrorPage(await (await server()).fetch(request, env, ctx));
    const [error] = logged.mock.calls[0] as [Error];
    expect(error.message).toBe(`h3 swallowed SSR error: ${H3_SWALLOWED}`);
  });

  it("answers with the error page, and logs why, when Start's handler throws", async () => {
    const thrown = new Error("handler crashed");
    start.fetch.mockRejectedValue(thrown);
    await expectErrorPage(await (await server()).fetch(request, env, ctx));
    expect(logged).toHaveBeenCalledWith(thrown);
  });
});

describe("a server entry module with no default export", () => {
  it("uses the module itself as the handler", async () => {
    vi.resetModules();
    const fetch = vi.fn(async () => new Response("from the module"));
    vi.doMock("@tanstack/react-start/server-entry", () => ({ default: undefined, fetch }));
    const answer = await (await server()).fetch(request, env, ctx);
    expect(await answer.text()).toBe("from the module");
    expect(fetch).toHaveBeenCalledWith(request, env, ctx);
    vi.doUnmock("@tanstack/react-start/server-entry");
  });
});
