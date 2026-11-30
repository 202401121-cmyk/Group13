/**
 * The app's start set-up (src/start.ts) and its router (src/router.tsx), US-32. Start's request middleware runs here
 * as Start would call it, with a stand-in `next`: an error from a page becomes the app's own error page, an HTTP
 * error (a redirect, a not-found) goes on to Start, and a server function call from another site is refused.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderErrorPage } from "@/lib/error-page";
import { getRouter } from "@/router";
import { startInstance } from "@/start";

type Ctx = { request: Request; handlerType: string; next: () => Promise<unknown> };
type Middleware = { options: { server: (ctx: Ctx) => Promise<unknown> } };

async function middlewares() {
  const options = (await startInstance.getOptions()) as unknown as {
    requestMiddleware: Middleware[];
  };
  return options.requestMiddleware;
}

const ORIGIN = "https://shopsense.example";
const call = (headers: Record<string, string> = {}) =>
  new Request(`${ORIGIN}/_serverFn/abc`, { method: "POST", headers });
const ok = new Response("handled");

let logged: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  logged = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => logged.mockRestore());

describe("Start's request middleware", () => {
  it("runs the error page first, then the cross-site check", async () => {
    const list = await middlewares();
    expect(list).toHaveLength(2);
    expect(list.every((m) => typeof m.options.server === "function")).toBe(true);
  });
});

describe("the error middleware", () => {
  async function run(next: () => Promise<unknown>) {
    const [errorMiddleware] = await middlewares();
    return errorMiddleware!.options.server({ request: call(), handlerType: "router", next });
  }

  it("passes a page's answer through", async () => {
    expect(await run(async () => ok)).toBe(ok);
    expect(logged).not.toHaveBeenCalled();
  });

  it.each([
    ["an Error", new Error("render failed")],
    ["a thrown string", "render failed"],
    ["a thrown null", null],
    ["an object with no status", { reason: "render failed" }],
  ])("answers %s with the app's error page, and logs it", async (_, thrown) => {
    const answer = (await run(async () => {
      throw thrown;
    })) as Response;
    expect(answer.status).toBe(500);
    expect(answer.headers.get("content-type")).toBe("text/html; charset=utf-8");
    expect(await answer.text()).toBe(renderErrorPage());
    expect(logged).toHaveBeenCalledWith(thrown);
  });

  it("lets an HTTP error (one with a status code) go on to Start", async () => {
    const redirect = { statusCode: 307, headers: { location: "/research" } };
    await expect(
      run(async () => {
        throw redirect;
      }),
    ).rejects.toBe(redirect);
    expect(logged).not.toHaveBeenCalled();
  });
});

describe("the cross-site check", () => {
  async function run(handlerType: string, request: Request) {
    const [, csrf] = await middlewares();
    const next = vi.fn(async () => ok);
    const answer = (await csrf!.options.server({ request, handlerType, next })) as Response;
    return { answer, next };
  }

  it("refuses a server function call from another site", async () => {
    const { answer, next } = await run("serverFn", call({ "Sec-Fetch-Site": "cross-site" }));
    expect(answer.status).toBe(403);
    expect(next).not.toHaveBeenCalled();
  });

  it("lets a server function call from the app itself through", async () => {
    const { answer, next } = await run("serverFn", call({ "Sec-Fetch-Site": "same-origin" }));
    expect(answer).toBe(ok);
    expect(next).toHaveBeenCalledOnce();
  });

  it("leaves page requests alone, wherever they come from", async () => {
    const { answer, next } = await run("router", call({ "Sec-Fetch-Site": "cross-site" }));
    expect(answer).toBe(ok);
    expect(next).toHaveBeenCalledOnce();
  });
});

describe("the router", () => {
  it("serves the app's pages, restores scroll and never serves a stale preload", () => {
    const router = getRouter();
    expect(router.options.scrollRestoration).toBe(true);
    expect(router.options.defaultPreloadStaleTime).toBe(0);
    expect(router.matchRoutes("/research").at(-1)?.routeId).toBe("/research");
    expect(router.matchRoutes("/s/sess_0123456789abcdef01234567/brief").at(-1)?.routeId).toBe(
      "/s/$sessionId/brief",
    );
  });

  it("makes a new router each time, so no request shares another's state", () => {
    expect(getRouter()).not.toBe(getRouter());
  });
});
