/**
 * The server's error capture: console.error keeps an error's stack and cause chain, and the last error logged (or
 * thrown and not caught) is handed to server.ts once, for 5 seconds.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type Capture = typeof import("./error-capture");

const realConsoleError = console.error;
let logged: unknown[][];

/** The module afresh, wrapping a console.error that records what reaches the log. */
async function freshCapture(): Promise<Capture> {
  vi.resetModules();
  logged = [];
  console.error = (...args: unknown[]) => void logged.push(args);
  return import("./error-capture");
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-01T00:00:00Z"));
});

afterEach(() => {
  console.error = realConsoleError;
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("describeError", () => {
  it("keeps the stack, a status, and each cause in the chain", async () => {
    const { describeError } = await freshCapture();
    const root = Object.assign(new Error("socket closed"), { statusCode: 502 });
    root.stack = "Error: socket closed\n    at fetch";
    const top = new Error("render failed", { cause: root });
    top.stack = "Error: render failed\n    at render";
    expect(describeError(top)).toBe(
      "Error: render failed\n    at render\ncaused by: Error: socket closed\n    at fetch (status 502)",
    );
  });

  it("uses the name and message when an error has no stack, and a status before a statusCode", async () => {
    const { describeError } = await freshCapture();
    const e = Object.assign(new TypeError("bad"), { status: 404, statusCode: 500 });
    Reflect.deleteProperty(e, "stack");
    expect(describeError(e)).toBe("TypeError: bad (status 404)");
  });

  it("ignores a status that isn't a number", async () => {
    const { describeError } = await freshCapture();
    const e = Object.assign(new Error("x"), { status: "500" });
    Reflect.deleteProperty(e, "stack");
    expect(describeError(e)).toBe("Error: x");
  });

  it("writes a string cause as it is, and an object cause as JSON", async () => {
    const { describeError } = await freshCapture();
    const withString = new Error("a", { cause: "the disk is full" });
    withString.stack = "Error: a";
    expect(describeError(withString)).toBe("Error: a\nthe disk is full");
    const withObject = new Error("b", { cause: { code: "E1" } });
    withObject.stack = "Error: b";
    expect(describeError(withObject)).toBe('Error: b\n{"code":"E1"}');
  });

  it("falls back to String() for what JSON can't write: a cycle, or a function", async () => {
    const { describeError } = await freshCapture();
    const cyclic: Record<string, unknown> = {};
    cyclic["self"] = cyclic;
    expect(describeError(cyclic)).toBe("[object Object]");
    expect(describeError(() => 1)).toBe("() => 1");
  });

  it("says nothing for null or undefined", async () => {
    const { describeError } = await freshCapture();
    expect(describeError(null)).toBe("");
    expect(describeError(undefined)).toBe("");
  });

  it("follows at most five errors down the chain", async () => {
    const { describeError } = await freshCapture();
    let e: Error = new Error("level 6");
    for (let level = 5; level >= 1; level--) e = new Error(`level ${level}`, { cause: e });
    const chain = [e];
    while (chain.at(-1)!.cause) chain.push(chain.at(-1)!.cause as Error);
    chain.forEach((err) => (err.stack = err.message));
    const text = describeError(e);
    expect(text.split("\n")).toEqual([
      "level 1",
      "caused by: level 2",
      "caused by: level 3",
      "caused by: level 4",
      "caused by: level 5",
    ]);
  });

  it("cuts a description at 8000 characters", async () => {
    const { describeError } = await freshCapture();
    const e = new Error("long");
    e.stack = "x".repeat(9000);
    expect(describeError(e)).toHaveLength(8000);
  });
});

describe("console.error", () => {
  it("expands an Error into its description, passes everything else on unchanged, and records the error", async () => {
    const { consumeLastCapturedError } = await freshCapture();
    const e = new Error("boom");
    e.stack = "Error: boom\n    at here";
    console.error("while rendering", e, 42);
    expect(logged).toEqual([["while rendering", "Error: boom\n    at here", 42]]);
    expect(consumeLastCapturedError()).toBe(e);
  });

  it("records nothing when no Error is logged", async () => {
    const { consumeLastCapturedError } = await freshCapture();
    console.error("just words");
    expect(logged).toEqual([["just words"]]);
    expect(consumeLastCapturedError()).toBeUndefined();
  });
});

describe("consumeLastCapturedError", () => {
  it("hands over the last error once", async () => {
    const { consumeLastCapturedError } = await freshCapture();
    const first = new Error("first");
    const second = new Error("second");
    console.error(first);
    console.error(second);
    expect(consumeLastCapturedError()).toBe(second);
    expect(consumeLastCapturedError()).toBeUndefined();
  });

  it("keeps an error for 5 seconds, and forgets an older one", async () => {
    const { consumeLastCapturedError } = await freshCapture();
    const fresh = new Error("fresh");
    console.error(fresh);
    vi.advanceTimersByTime(5_000);
    expect(consumeLastCapturedError()).toBe(fresh);

    console.error(new Error("stale"));
    vi.advanceTimersByTime(5_001);
    expect(consumeLastCapturedError()).toBeUndefined();
  });
});

describe("errors that are never logged", () => {
  it("records an uncaught error's own Error, or the event when it has none", async () => {
    const { consumeLastCapturedError } = await freshCapture();
    const e = new Error("uncaught");
    window.dispatchEvent(new ErrorEvent("error", { error: e }));
    expect(consumeLastCapturedError()).toBe(e);

    const bare = new ErrorEvent("error", { message: "script error" });
    window.dispatchEvent(bare);
    expect(consumeLastCapturedError()).toBe(bare);
  });

  it("records an unhandled rejection's reason", async () => {
    const { consumeLastCapturedError } = await freshCapture();
    const reason = new Error("rejected");
    window.dispatchEvent(Object.assign(new Event("unhandledrejection"), { reason }));
    expect(consumeLastCapturedError()).toBe(reason);
  });

  it("listens for nothing where there is no addEventListener, as on a server without one", async () => {
    vi.stubGlobal("addEventListener", undefined);
    const { consumeLastCapturedError } = await freshCapture();
    vi.unstubAllGlobals();
    window.dispatchEvent(new ErrorEvent("error", { error: new Error("not heard") }));
    expect(consumeLastCapturedError()).toBeUndefined();
  });
});
