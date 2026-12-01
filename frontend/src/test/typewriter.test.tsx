/**
 * The home page's typed headline (Typewriter): the full text is laid out from the start and read once by screen
 * readers; the visible copy types in letter by letter once it scrolls into view, with a cursor while it types, then
 * calls onDone. Reduced motion shows it all at once. Animation frames, the clock and the observer are all fakes.
 */
import { act, type ReactElement, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { Typewriter, type TypeSegment } from "@/components/shopsense/Typewriter";

/** A stand-in IntersectionObserver: the test says when the headline is in view. */
class FakeObserver {
  static made: FakeObserver[] = [];
  observed: Element[] = [];
  disconnected = false;
  constructor(
    readonly callback: (entries: { isIntersecting: boolean }[]) => void,
    readonly options: { threshold: number },
  ) {
    FakeObserver.made.push(this);
  }
  observe(el: Element) {
    this.observed.push(el);
  }
  disconnect() {
    this.disconnected = true;
  }
  /** The browser reporting the element's visibility. */
  report(entries: { isIntersecting: boolean }[]) {
    act(() => this.callback(entries));
  }
}

/** Animation frames the test runs one at a time, at the time it chooses. */
let frames: Map<number, FrameRequestCallback>;
let nextFrame: number;
const cancelled: number[] = [];

function runFrame(at: number) {
  const pending = [...frames.entries()];
  frames.clear();
  act(() => pending.forEach(([, cb]) => cb(at)));
}

const originalMatchMedia = window.matchMedia;

function reducedMotion(on: boolean) {
  window.matchMedia = ((query: string) => ({
    ...originalMatchMedia(query),
    matches: on && query === "(prefers-reduced-motion: reduce)",
  })) as typeof window.matchMedia;
}

let root: Root | null = null;
let host: HTMLElement;

beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  FakeObserver.made = [];
  frames = new Map();
  nextFrame = 1;
  cancelled.length = 0;
  vi.stubGlobal("IntersectionObserver", FakeObserver);
  vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
    const id = nextFrame++;
    frames.set(id, cb);
    return id;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => {
    cancelled.push(id);
    frames.delete(id);
  });
  vi.spyOn(performance, "now").mockReturnValue(0);
  reducedMotion(false);
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
  window.matchMedia = originalMatchMedia;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

function render(element: ReactElement) {
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  act(() => root!.render(element));
  return host;
}

function rerender(element: ReactElement) {
  act(() => root!.render(element));
}

/** What a sighted shopper sees typed so far: the animated copy without its hidden (untyped) letters. */
function typed(): string {
  const shown = host.querySelector("[aria-hidden]")!;
  const walker = document.createTreeWalker(shown, NodeFilter.SHOW_TEXT);
  let out = "";
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (!n.parentElement?.closest(".invisible")) out += n.textContent;
  }
  return out;
}

function screenReaderText(): string | null | undefined {
  return host.querySelector(".sr-only")?.textContent;
}

function cursors(): Element[] {
  return [...host.querySelectorAll(".type-cursor")];
}

const HEADLINE: TypeSegment[] = [
  "Find ",
  { text: "the best", as: "em", className: "accent" },
  { br: true },
  "laptop",
];
const FULL = "Find the bestlaptop"; // 19 letters; the line break adds none

describe("the typed headline", () => {
  it("types in once it is in view, with a cursor at the typing point, then calls onDone", () => {
    const onDone = vi.fn();
    render(<Typewriter segments={HEADLINE} speed={10} onDone={onDone} />);

    // Screen readers get the whole sentence once, with a space for the line break.
    expect(screenReaderText()).toBe("Find the best laptop");
    expect(host.firstElementChild?.tagName).toBe("P");
    expect(host.querySelector("br")).not.toBeNull();
    // Nothing typed until the headline scrolls into view.
    expect(typed()).toBe("");
    expect(FakeObserver.made).toHaveLength(1);
    const observer = FakeObserver.made[0]!;
    expect(observer.options).toEqual({ threshold: 0.4 });
    expect(observer.observed).toEqual([host.firstElementChild]);

    observer.report([]); // no entry at all: still waiting
    observer.report([{ isIntersecting: false }]);
    expect(frames.size).toBe(0);
    expect(observer.disconnected).toBe(false);

    observer.report([{ isIntersecting: true }]);
    expect(observer.disconnected).toBe(true);
    expect(frames.size).toBe(1);

    runFrame(35); // 3 letters at 10 ms each
    expect(typed()).toBe("Fin");
    expect(cursors()).toHaveLength(1);
    expect(cursors()[0]!.closest("em")).toBeNull();

    runFrame(100); // 10 letters: into the emphasised words
    expect(typed()).toBe("Find the b");
    const em = host.querySelector("em.accent")!;
    expect(em.textContent).toBe("the best");
    expect(cursors()).toHaveLength(1);
    expect(cursors()[0]!.parentElement).toBe(em);

    runFrame(1000); // everything typed, the cursor waits at the end for a moment
    expect(typed()).toBe(FULL);
    expect(frames.size).toBe(0);
    expect(cursors()).toHaveLength(1);
    expect(cursors()[0]!.parentElement).toBe(host.querySelector("[aria-hidden]"));
    act(() => vi.advanceTimersByTime(349));
    expect(onDone).not.toHaveBeenCalled();

    act(() => vi.advanceTimersByTime(1));
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(cursors()).toHaveLength(0);
    expect(typed()).toBe(FULL);
  });

  it("uses the tag it is given, and types at 28 ms a letter by default", () => {
    render(<Typewriter as="h1" segments={["Hello"]} className="headline" />);
    expect(host.querySelector("h1.headline")).not.toBeNull();
    FakeObserver.made[0]!.report([{ isIntersecting: true }]);
    runFrame(27);
    expect(typed()).toBe("");
    runFrame(56);
    expect(typed()).toBe("He");
  });

  it("with reduced motion shows the whole text at once and calls onDone, with no observer", () => {
    reducedMotion(true);
    const onDone = vi.fn();
    render(<Typewriter segments={HEADLINE} onDone={onDone} />);
    expect(typed()).toBe(FULL);
    expect(cursors()).toHaveLength(0);
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(FakeObserver.made).toHaveLength(0);
    expect(frames.size).toBe(0);
  });

  it("waits for start, even when in view", () => {
    render(<Typewriter segments={["Ready"]} start={false} speed={10} />);
    FakeObserver.made[0]!.report([{ isIntersecting: true }]);
    expect(frames.size).toBe(0);
    expect(typed()).toBe("");

    rerender(<Typewriter segments={["Ready"]} start speed={10} />);
    expect(frames.size).toBe(1);
    runFrame(50);
    expect(typed()).toBe("Ready");
  });

  it("does not type again once finished, even when its speed changes", () => {
    const onDone = vi.fn();
    render(<Typewriter segments={["Done"]} speed={10} onDone={onDone} />);
    FakeObserver.made[0]!.report([{ isIntersecting: true }]);
    runFrame(100);
    act(() => vi.advanceTimersByTime(350));
    expect(onDone).toHaveBeenCalledTimes(1);

    rerender(<Typewriter segments={["Done"]} speed={5} onDone={onDone} />);
    expect(frames.size).toBe(0);
    expect(typed()).toBe("Done");
    expect(onDone).toHaveBeenCalledTimes(1);
  });

  it("calls the latest onDone it was given", () => {
    const first = vi.fn();
    const latest = vi.fn();
    render(<Typewriter segments={["Hi"]} speed={10} onDone={first} />);
    FakeObserver.made[0]!.report([{ isIntersecting: true }]);
    runFrame(100);
    rerender(<Typewriter segments={["Hi"]} speed={10} onDone={latest} />);
    act(() => vi.advanceTimersByTime(350));
    expect(first).not.toHaveBeenCalled();
    expect(latest).toHaveBeenCalledTimes(1);
  });

  it("leaving the page mid-typing cancels the next frame", () => {
    render(<Typewriter segments={["Leaving"]} speed={10} />);
    FakeObserver.made[0]!.report([{ isIntersecting: true }]);
    runFrame(20);
    expect(typed()).toBe("Le");
    const pending = [...frames.keys()];
    act(() => root!.unmount());
    root = null;
    expect(cancelled).toEqual(pending);
    expect(FakeObserver.made[0]!.disconnected).toBe(true);
  });

  it("leaving the page after the last letter never calls onDone", () => {
    const onDone = vi.fn();
    render(<Typewriter segments={["Gone"]} speed={10} onDone={onDone} />);
    FakeObserver.made[0]!.report([{ isIntersecting: true }]);
    runFrame(100);
    act(() => root!.unmount());
    root = null;
    act(() => vi.advanceTimersByTime(1000));
    expect(onDone).not.toHaveBeenCalled();
  });

  it("a tag that takes no ref is never watched, so it stays untyped", () => {
    function Plain({ children, className }: { children?: ReactNode; className?: string }) {
      return <div className={className}>{children}</div>;
    }
    render(<Typewriter as={Plain} segments={["Plain"]} />);
    expect(FakeObserver.made).toHaveLength(0);
    expect(typed()).toBe("");
    expect(screenReaderText()).toBe("Plain");
  });
});
