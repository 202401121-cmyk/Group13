/**
 * The decorative motion (D-45): a block reveals once as it comes into view, a loop runs only on screen and only after
 * the page has loaded, and with reduced motion (or no IntersectionObserver) everything simply shows, still. The
 * browser's observer and media query are faked, so each test drives exactly what the browser would report.
 */
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { useVisualMotion } from "@/hooks/useVisualMotion";

let root: Root | null = null;

/** The one observer the hook made last, with what it watches. */
class FakeObserver {
  static last: FakeObserver | null = null;
  static made = 0;
  watched = new Set<Element>();
  disconnected = false;
  constructor(
    readonly callback: IntersectionObserverCallback,
    readonly options?: IntersectionObserverInit,
  ) {
    FakeObserver.last = this;
    FakeObserver.made += 1;
  }
  observe(el: Element) {
    this.watched.add(el);
  }
  unobserve(el: Element) {
    this.watched.delete(el);
  }
  disconnect() {
    this.disconnected = true;
    this.watched.clear();
  }
  /** The browser saying these elements came into view (or left it). */
  report(entries: [Element, boolean][]) {
    act(() =>
      this.callback(
        entries.map(([target, isIntersecting]) => ({ target, isIntersecting })) as never,
        this as never,
      ),
    );
  }
}

/** A reduced-motion preference the test can switch, as the shopper would in their settings. */
function preference(reduce: boolean) {
  const listeners = new Set<() => void>();
  const query = {
    matches: reduce,
    addEventListener: vi.fn((_: string, l: () => void) => listeners.add(l)),
    removeEventListener: vi.fn((_: string, l: () => void) => listeners.delete(l)),
    change(next: boolean) {
      query.matches = next;
      act(() => listeners.forEach((l) => l()));
    },
    get listening() {
      return listeners.size;
    },
  };
  vi.spyOn(window, "matchMedia").mockImplementation(() => query as unknown as MediaQueryList);
  return query;
}

function Motion({ attach = true, self = true }: { attach?: boolean; self?: boolean }) {
  const ref = useVisualMotion<HTMLDivElement>();
  return (
    <div ref={attach ? ref : undefined} data-reveal={self ? "" : undefined} id="card">
      <span data-motion-loop="" id="loop" />
      <span data-reveal="" data-motion-loop="" id="both" />
      <span id="still" />
    </div>
  );
}

function draw(attach = true, self = true) {
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  act(() => root!.render(<Motion attach={attach} self={self} />));
}

const el = (id: string) => document.getElementById(id)!;
const classes = (id: string) => [...el(id).classList].sort();

beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

beforeEach(() => {
  FakeObserver.last = null;
  FakeObserver.made = 0;
  vi.stubGlobal("IntersectionObserver", FakeObserver);
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("useVisualMotion", () => {
  it("hides what reveals until it is seen, watches the block itself and what is in it", () => {
    preference(false);
    draw();
    const observer = FakeObserver.last!;
    expect(observer.options).toEqual({ threshold: 0.12 });
    expect([...observer.watched].map((e) => e.id)).toEqual(["card", "loop", "both"]);
    expect(classes("card")).toEqual(["reveal-pending"]);
    expect(classes("both")).toEqual(["motion-ready", "reveal-pending"]);
    expect(classes("still")).toEqual([]);
  });

  it("reveals a block once it is seen, and stops watching it; a loop runs only while on screen", () => {
    preference(false);
    draw();
    const observer = FakeObserver.last!;
    observer.report([
      [el("card"), false],
      [el("loop"), true],
    ]);
    expect(classes("card")).toEqual(["reveal-pending"]); // not seen yet
    expect(classes("loop")).toEqual(["motion-ready", "motion-visible"]);
    observer.report([
      [el("card"), true],
      [el("both"), true],
    ]);
    expect(classes("card")).toEqual(["reveal-complete"]);
    expect(classes("both")).toEqual(["motion-ready", "motion-visible", "reveal-complete"]);
    expect(observer.watched.has(el("card"))).toBe(false); // revealed for good
    expect(observer.watched.has(el("both"))).toBe(true); // still a loop to pause off screen
    observer.report([[el("loop"), false]]);
    expect(classes("loop")).toEqual(["motion-ready"]);
  });

  it("starts loops only once the page has loaded", () => {
    preference(false);
    const state = vi.spyOn(document, "readyState", "get").mockReturnValue("loading");
    draw();
    expect(classes("loop")).toEqual([]);
    state.mockReturnValue("complete");
    act(() => window.dispatchEvent(new Event("load")));
    expect(classes("loop")).toEqual(["motion-ready"]);
  });

  it("with reduced motion, shows everything still, at once", () => {
    preference(true);
    draw();
    expect(FakeObserver.made).toBe(0);
    expect(classes("card")).toEqual(["reveal-complete"]);
    expect(classes("both")).toEqual(["reveal-complete"]);
    expect(classes("loop")).toEqual([]);
  });

  it("without IntersectionObserver, shows everything still, at once", () => {
    preference(false);
    vi.unstubAllGlobals();
    const saved = (window as { IntersectionObserver?: unknown }).IntersectionObserver;
    delete (window as { IntersectionObserver?: unknown }).IntersectionObserver;
    try {
      draw();
    } finally {
      if (saved) (window as { IntersectionObserver?: unknown }).IntersectionObserver = saved;
    }
    expect(classes("card")).toEqual(["reveal-complete"]);
    expect(classes("loop")).toEqual([]);
  });

  it("follows the preference as it changes, and never hides what was already revealed", () => {
    const query = preference(false);
    draw();
    const first = FakeObserver.last!;
    first.report([[el("card"), true]]);
    query.change(true);
    expect(first.disconnected).toBe(true);
    expect(classes("loop")).toEqual([]);
    expect(classes("both")).toEqual(["reveal-complete"]);
    query.change(false);
    const second = FakeObserver.last!;
    expect(second).not.toBe(first);
    expect(classes("card")).toEqual(["reveal-complete"]); // not pending again
    expect(classes("both")).toEqual(["motion-ready", "reveal-complete"]);
  });

  it("stops watching and listening when it goes", () => {
    const query = preference(false);
    vi.spyOn(document, "readyState", "get").mockReturnValue("loading");
    draw();
    const observer = FakeObserver.last!;
    const removed = vi.spyOn(window, "removeEventListener");
    act(() => root!.unmount());
    root = null;
    expect(observer.disconnected).toBe(true);
    expect(query.listening).toBe(0);
    expect(removed).toHaveBeenCalledWith("load", expect.any(Function));
  });

  it("a block that doesn't reveal itself moves only what is in it", () => {
    preference(false);
    draw(true, false);
    expect([...FakeObserver.last!.watched].map((e) => e.id)).toEqual(["loop", "both"]);
    expect(classes("card")).toEqual([]);
  });

  it("does nothing when it is given no element", () => {
    const query = preference(false);
    draw(false);
    expect(FakeObserver.made).toBe(0);
    expect(query.addEventListener).not.toHaveBeenCalled();
    expect(classes("card")).toEqual([]);
  });
});
