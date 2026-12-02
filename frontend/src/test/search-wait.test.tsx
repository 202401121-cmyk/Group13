/**
 * US-47: over the search limit, the backend answers 429 with Retry-After. The wait is held in this tab and counts
 * down once a second, and the note says "You can search again in N seconds". Fake timers only: nothing waits for real.
 */
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { SearchWaitNote } from "@/components/results/SearchWaitNote";
import { MESSAGES } from "@/lib/api/client";
import { MOCK_LIMIT_WAIT_S, createMockResearchService } from "@/lib/results/mockService";
import {
  DEFAULT_WAIT_S,
  MAX_WAIT_S,
  holdSearches,
  searchWaitSeconds,
  searchWaitText,
  useSearchWait,
} from "@/lib/results/searchWait";

let root: Root | null = null;

// One fake clock for the whole file: the wait is the module's own, so time must only go forward.
beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.useFakeTimers();
});

afterAll(() => {
  vi.useRealTimers();
});

afterEach(async () => {
  // Every test lets its wait run out, so the next one starts with none.
  await vi.advanceTimersByTimeAsync(MAX_WAIT_S * 1000);
  expect(searchWaitSeconds()).toBe(0);
  if (root) act(() => root!.unmount());
  root = null;
  document.body.innerHTML = "";
});

function Probe() {
  const wait = useSearchWait();
  return (
    <div>
      <SearchWaitNote seconds={wait} />
      <button type="button" disabled={wait > 0}>
        Try again
      </button>
    </div>
  );
}

function mount() {
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  act(() => root!.render(<Probe />));
}

const note = () => document.querySelector('[role="timer"]')?.textContent ?? null;
const button = () => document.querySelector("button")!;
const tick = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

describe("the wait", () => {
  it("counts down once a second from Retry-After, to nothing", async () => {
    holdSearches(3);
    expect(searchWaitSeconds()).toBe(3);
    await vi.advanceTimersByTimeAsync(999);
    expect(searchWaitSeconds()).toBe(3);
    await vi.advanceTimersByTimeAsync(1);
    expect(searchWaitSeconds()).toBe(2);
    await vi.advanceTimersByTimeAsync(2000);
    expect(searchWaitSeconds()).toBe(0);
  });

  it("with no usable Retry-After, waits the backend's minute", () => {
    for (const missing of [null, -4, Number.NaN]) {
      holdSearches(missing);
      expect(searchWaitSeconds()).toBe(DEFAULT_WAIT_S);
    }
  });

  it("Retry-After 0 still waits about a second", async () => {
    holdSearches(0);
    expect(searchWaitSeconds()).toBe(1);
    await vi.advanceTimersByTimeAsync(1000);
    expect(searchWaitSeconds()).toBe(0);
  });

  it("a very long wait is cut to an hour", () => {
    holdSearches(10 * MAX_WAIT_S);
    expect(searchWaitSeconds()).toBe(MAX_WAIT_S);
  });

  it("a shorter wait never cuts one already held; a longer one replaces it", async () => {
    holdSearches(10);
    holdSearches(3);
    expect(searchWaitSeconds()).toBe(10);
    await vi.advanceTimersByTimeAsync(500);
    holdSearches(20); // 20 s from now
    expect(searchWaitSeconds()).toBe(20);
    await vi.advanceTimersByTimeAsync(19_000);
    expect(searchWaitSeconds()).toBe(1);
  });
});

describe("what the shopper sees", () => {
  it("says when they can search again, counting down, with the button held until then", async () => {
    mount();
    expect(note()).toBeNull();
    expect(button().disabled).toBe(false);
    act(() => holdSearches(2));
    expect(note()).toBe("You can search again in 2 seconds.");
    expect(button().disabled).toBe(true);
    await tick(1000);
    expect(note()).toBe("You can search again in 1 second.");
    expect(button().disabled).toBe(true);
    await tick(1000);
    expect(note()).toBeNull();
    expect(button().disabled).toBe(false);
  });

  it("a tab coming back to the front catches up at once, whatever its timers did", async () => {
    const host = document.body.appendChild(document.createElement("div"));
    root = createRoot(host);
    act(() =>
      root!.render(
        <>
          <Probe />
          <Probe />
        </>,
      ),
    );
    act(() => holdSearches(5));
    expect(note()).toBe("You can search again in 5 seconds.");
    vi.setSystemTime(Date.now() + 3000); // time passed, but a background tab's timer didn't run
    expect(note()).toBe("You can search again in 5 seconds.");
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    expect(note()).toBe("You can search again in 2 seconds.");
    await tick(2000);
    expect(note()).toBeNull();
    act(() => void document.dispatchEvent(new Event("visibilitychange"))); // nothing held: nothing to do
    expect(note()).toBeNull();
  });

  it("once nobody shows the wait, the page no longer listens for the tab", () => {
    const remove = vi.spyOn(document, "removeEventListener");
    mount();
    act(() => root!.unmount());
    root = null;
    expect(remove).toHaveBeenCalledWith("visibilitychange", expect.any(Function));
    remove.mockRestore();
  });

  it("the server draws no wait", () => {
    holdSearches(5);
    expect(renderToString(<Probe />)).not.toContain("search again");
  });

  it("speaks plainly, one second or many", () => {
    expect(searchWaitText(1)).toBe("You can search again in 1 second.");
    expect(searchWaitText(45)).toBe("You can search again in 45 seconds.");
  });
});

describe("the preview (mock mode)", () => {
  it("its 'Too many searches' scenario answers as the backend's 429 would", async () => {
    const started = createMockResearchService()
      .start({
        sessionId: "sess_mockwait1",
        category: "laptop",
        rubric: [],
        mustHaves: [],
        exclusions: [],
        scenario: "too-many",
      })
      .catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(5_000);
    await expect(started).resolves.toMatchObject({
      kind: "limited",
      message: MESSAGES.limited,
      retryAfterS: MOCK_LIMIT_WAIT_S,
    });
  });
});
