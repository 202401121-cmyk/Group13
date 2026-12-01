import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { withTimeout } from "./questions";

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("withTimeout", () => {
  /** Whether the promise has settled yet, read without waiting on it. */
  function watch(promise: Promise<unknown>) {
    let settled = false;
    promise.then(
      () => (settled = true),
      () => (settled = true),
    );
    return () => settled;
  }

  it("fails with the given message once the time limit passes, and not before", async () => {
    const result = withTimeout(new Promise(() => {}), 1000, "Too slow.");
    const settled = watch(result);
    const failed = expect(result).rejects.toThrow("Too slow.");
    await vi.advanceTimersByTimeAsync(999);
    expect(settled()).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    await failed;
  });

  it("fails with the plain message when none is given, and not before", async () => {
    const result = withTimeout(new Promise(() => {}), 50);
    const settled = watch(result);
    const failed = expect(result).rejects.toThrow("This is taking too long. Please try again.");
    await vi.advanceTimersByTimeAsync(49);
    expect(settled()).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    await failed;
  });

  it("gives the answer when it comes in time, and leaves no timer behind", async () => {
    await expect(withTimeout(Promise.resolve("ok"), 1000)).resolves.toBe("ok");
    expect(vi.getTimerCount()).toBe(0);
  });
});
