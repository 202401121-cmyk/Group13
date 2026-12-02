/**
 * The S6-26 redesign's own pieces: the live panel's cards and badges, the home page's illustration loop, the section
 * blocks, the research screen's stage times and the score meter. The browser's observer and motion setting are faked,
 * so each test drives exactly what the browser would report.
 */
import { act, type ReactElement } from "react";
import { createRoot } from "react-dom/client";
import { Search } from "lucide-react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { StateBadge, StepCard, type StepState } from "@/components/shopsense/live-panel";
import { DEMO_STEPS, STEP_MS, StepDemo } from "@/components/shopsense/StepDemo";
import {
  BadgeRow,
  ChipRow,
  FeatureList,
  FramedSection,
  PromiseGrid,
  StatStrip,
} from "@/components/shopsense/sections";
import { ResearchProgress } from "@/components/results/ResearchProgress";
import { stageTime, useStageTimes } from "@/components/results/stageTimes";
import { ScoreMeter } from "@/components/results/ResultCard";
import { stageRows } from "@/lib/results/progress";
import type { ProgressEvent, ProgressStatus } from "@/lib/results/types";

/** Renders with React itself into a fresh element on the page. */
function render(el: ReactElement) {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  act(() => root.render(el));
  return {
    container,
    rerender: (next: ReactElement) => act(() => root.render(next)),
    unmount: () => {
      act(() => root.unmount());
      container.remove();
    },
  };
}

/** The page's text, to look for words in. */
const pageText = () => document.body.textContent ?? "";
const heading = (name: string) =>
  [...document.querySelectorAll("h1, h2, h3, h4")].find((h) => h.textContent === name);
const labelled = (name: string) => document.querySelector(`[aria-label="${name}"]`);

afterEach(() => {
  document.body.innerHTML = "";
});

const ev = (id: number, stage: string, status: ProgressStatus): ProgressEvent => ({
  id,
  stage,
  status,
  message: `${stage} ${status}`,
  sources: {},
});

describe("the live panel", () => {
  it("says every state in a word, with a turning icon only while running", () => {
    const states: StepState[] = ["waiting", "running", "done", "skipped", "failed"];
    const { container } = render(
      <div>
        {states.map((s) => (
          <StateBadge key={s} state={s} />
        ))}
        <StateBadge state="done">!</StateBadge>
      </div>,
    );
    for (const word of ["Waiting", "Running", "Done", "Skipped", "Failed"])
      expect(pageText()).toContain(word);
    expect(container.querySelectorAll(".animate-spin")).toHaveLength(1);
    expect(container.querySelectorAll("svg")).toHaveLength(5); // waiting has no icon
    expect(container.textContent).toContain("Done!");
  });

  it("a card shows its state, marks the current step and fills the thread once the step has ended", () => {
    const { container } = render(
      <ol>
        <StepCard state="done" marker={1} title="First" detail="It ended." />
        <StepCard state="running" marker={2} title="Second" current aside={<span>4 s</span>} />
        <StepCard state="waiting" marker={3} title="Third" last className="extra" />
      </ol>,
    );
    const items = container.querySelectorAll("li");
    expect(items).toHaveLength(3);
    expect(items[1]!.getAttribute("aria-current")).toBe("step");
    expect(items[0]!.getAttribute("aria-current")).toBeNull();
    expect(items[2]!.className).toContain("extra");
    expect(container.querySelectorAll("[data-state]")[1]!.getAttribute("data-state")).toBe(
      "running",
    );
    const threads = [...container.querySelectorAll<HTMLElement>(".step-thread")];
    expect(threads).toHaveLength(2); // the last card has none
    expect(threads.map((t) => t.style.getPropertyValue("--thread-fill"))).toEqual(["1", "0"]);
    expect(pageText()).toContain("It ended.");
    expect(pageText()).toContain("4 s");
  });
});

class FakeObserver {
  static last: FakeObserver | null = null;
  disconnected = false;
  constructor(readonly callback: IntersectionObserverCallback) {
    FakeObserver.last = this;
  }
  observe() {}
  unobserve() {}
  disconnect() {
    this.disconnected = true;
  }
  report(isIntersecting: boolean) {
    act(() => this.callback([{ isIntersecting } as IntersectionObserverEntry], this as never));
  }
}

const states = (container: HTMLElement) =>
  [...container.querySelectorAll("[data-state]")].map((e) => e.getAttribute("data-state"));

describe("the home page's illustration of a search", () => {
  const original = window.matchMedia;
  afterEach(() => {
    vi.useRealTimers();
    window.matchMedia = original;
    vi.unstubAllGlobals();
  });

  it("is labelled as an illustration, and without an observer shows every step done", () => {
    const { container } = render(<StepDemo />);
    expect(pageText()).toContain("Illustration · not a live search");
    expect(states(container)).toEqual(["done", "done", "done", "done"]);
    for (const step of DEMO_STEPS) expect(pageText()).toContain(step.done);
  });

  it("stays finished and still for reduced motion", () => {
    vi.stubGlobal("IntersectionObserver", FakeObserver);
    window.matchMedia = ((q: string) => ({
      ...original(q),
      matches: true,
    })) as typeof window.matchMedia;
    FakeObserver.last = null;
    const { container } = render(<StepDemo />);
    expect(FakeObserver.last).toBeNull();
    expect(states(container)).toEqual(["done", "done", "done", "done"]);
  });

  describe("with motion", () => {
    beforeEach(() => {
      vi.useFakeTimers();
      vi.stubGlobal("IntersectionObserver", FakeObserver);
    });

    it("runs each step in turn, once, only while on screen, in under 5 s, then stays finished", () => {
      const { container, unmount } = render(<StepDemo />);
      expect(states(container)).toEqual(["running", "waiting", "waiting", "waiting"]);
      act(() => void vi.advanceTimersByTime(STEP_MS * 3));
      expect(states(container)[0]).toBe("running"); // off screen: nothing moves

      FakeObserver.last!.report(true);
      act(() => void vi.advanceTimersByTime(STEP_MS));
      expect(states(container)).toEqual(["done", "running", "waiting", "waiting"]);
      expect(pageText()).toContain(DEMO_STEPS[0].done);
      expect(pageText()).toContain(DEMO_STEPS[1].doing);
      FakeObserver.last!.report(false);
      act(() => void vi.advanceTimersByTime(STEP_MS * 2));
      expect(states(container)).toEqual(["done", "running", "waiting", "waiting"]);
      FakeObserver.last!.report(true);
      act(() => void vi.advanceTimersByTime(STEP_MS * 3));
      expect(states(container)).toEqual(["done", "done", "done", "done"]);
      act(() => void vi.advanceTimersByTime(STEP_MS * 10));
      expect(states(container)).toEqual(["done", "done", "done", "done"]);
      expect(STEP_MS * DEMO_STEPS.length).toBeLessThan(5_000);
      unmount();
      expect(FakeObserver.last!.disconnected).toBe(true);
    });

    it("shows every step done at once when reduced motion is switched on meanwhile", () => {
      const listeners = new Set<() => void>();
      const query = {
        matches: false,
        addEventListener: (_: string, l: () => void) => listeners.add(l),
        removeEventListener: (_: string, l: () => void) => listeners.delete(l),
      };
      window.matchMedia = (() => query) as unknown as typeof window.matchMedia;
      const { container, unmount } = render(<StepDemo />);
      expect(states(container)[0]).toBe("running");
      act(() => listeners.forEach((l) => l())); // a change that isn't to reduced motion does nothing
      expect(states(container)[0]).toBe("running");
      query.matches = true;
      act(() => listeners.forEach((l) => l()));
      expect(states(container)).toEqual(["done", "done", "done", "done"]);
      unmount();
      expect(listeners.size).toBe(0);
    });

    it("treats an empty report as off screen", () => {
      const { container } = render(<StepDemo />);
      act(() => FakeObserver.last!.callback([], FakeObserver.last as never));
      act(() => void vi.advanceTimersByTime(STEP_MS * 2));
      expect(states(container)[0]).toBe("running");
    });
  });
});

describe("the section blocks", () => {
  const Icon = Search;
  it("compose a framed band, a stat strip, lists, a grid and tiles", () => {
    const { container } = render(
      <>
        <FramedSection id="band" inner="tall" className="mine" aria-labelledby="t">
          <StatStrip
            title="Figures"
            titleId="t"
            items={[
              { label: "Steps", value: 8 },
              { label: "Kept", value: "24 h" },
            ]}
          />
          <FeatureList items={[{ icon: Icon, title: "A feature", text: "What it does." }]} />
          <ChipRow items={["One", "Two"]} label="Chips" />
          <ChipRow items={["Three"]} />
          <PromiseGrid items={[{ icon: Icon, title: "A promise", text: "Kept." }]} />
          <BadgeRow items={["Kept rule"]} label="Rules" />
        </FramedSection>
      </>,
    );
    const band = container.querySelector("#band")!;
    expect(band.className).toContain("section-frame");
    expect(band.className).toContain("mine");
    expect(band.querySelector(".tall")).not.toBeNull();
    expect(heading("Figures")!.id).toBe("t");
    expect([...container.querySelectorAll("dt")].map((d) => d.textContent)).toEqual([
      "Steps",
      "Kept",
    ]);
    expect([...container.querySelectorAll("dd")].map((d) => d.textContent)).toEqual(["8", "24 h"]);
    expect(heading("A feature")).toBeDefined();
    expect(labelled("Chips")!.children).toHaveLength(2);
    expect(heading("A promise")).toBeDefined();
    expect(labelled("Rules")!.textContent).toBe("Kept rule");
  });
});

describe("how long each stage took", () => {
  it("is said in seconds, or minutes and seconds", () => {
    expect(stageTime(200)).toBe("under 1 s");
    expect(stageTime(4_400)).toBe("4 s");
    expect(stageTime(65_000)).toBe("1 m 05 s");
  });

  it("is shown only for a stage this screen watched start and end", () => {
    let clock = 1_000;
    const now = () => clock;
    const times: Map<string, number>[] = [];
    function Probe({ events }: { events: ProgressEvent[] }) {
      times.push(useStageTimes(stageRows(events), now));
      return null;
    }
    const { rerender } = render(<Probe events={[]} />);
    rerender(<Probe events={[ev(1, "research", "started")]} />);
    clock = 4_000;
    rerender(<Probe events={[ev(1, "research", "started"), ev(2, "research", "done")]} />);
    expect(times.at(-1)!.get("research")).toBe(3_000);
    // Already ended when first seen (a replay): no time.
    rerender(
      <Probe
        events={[
          ev(1, "research", "started"),
          ev(2, "research", "done"),
          ev(3, "extract", "started"),
          ev(4, "extract", "done"),
        ]}
      />,
    );
    expect(times.at(-1)!.has("extract")).toBe(false);
    // The end is kept once seen, however long the screen stays open.
    clock = 9_000;
    rerender(<Probe events={[ev(1, "research", "started"), ev(2, "research", "done")]} />);
    expect(times.at(-1)!.get("research")).toBe(3_000);
  });

  it("gives no time to a stage already running when the screen first draws (a reload mid-run)", () => {
    let clock = 60_000;
    const times: Map<string, number>[] = [];
    function Probe({ events }: { events: ProgressEvent[] }) {
      times.push(useStageTimes(stageRows(events), () => clock));
      return null;
    }
    const { rerender } = render(<Probe events={[ev(1, "research", "started")]} />);
    clock = 65_000;
    rerender(<Probe events={[ev(1, "research", "started"), ev(2, "research", "done")]} />);
    expect(times.at(-1)!.has("research")).toBe(false);
    // The next stage, seen from its start, does get its time.
    rerender(
      <Probe
        events={[
          ev(1, "research", "started"),
          ev(2, "research", "done"),
          ev(3, "extract", "started"),
        ]}
      />,
    );
    clock = 68_000;
    rerender(
      <Probe
        events={[
          ev(1, "research", "started"),
          ev(2, "research", "done"),
          ev(3, "extract", "started"),
          ev(4, "extract", "done"),
        ]}
      />,
    );
    expect(times.at(-1)!.get("extract")).toBe(3_000);
  });

  it("never shows a time that runs backwards", () => {
    let clock = 5_000;
    const times: Map<string, number>[] = [];
    function Probe({ events }: { events: ProgressEvent[] }) {
      times.push(useStageTimes(stageRows(events), () => clock));
      return null;
    }
    const { rerender } = render(<Probe events={[]} />);
    rerender(<Probe events={[ev(1, "verify", "started")]} />);
    clock = 1_000; // the device's clock was set back
    rerender(<Probe events={[ev(1, "verify", "started"), ev(2, "verify", "failed")]} />);
    expect(times.at(-1)!.has("verify")).toBe(false);
  });

  it("the progress list shows the time it watched, read out with its word", () => {
    vi.useFakeTimers();
    vi.setSystemTime(10_000);
    const { rerender, container } = render(<ResearchProgress events={[]} />);
    rerender(<ResearchProgress events={[ev(1, "research", "started")]} />);
    expect(container.textContent).not.toContain("Took");
    vi.setSystemTime(16_000);
    rerender(
      <ResearchProgress events={[ev(1, "research", "started"), ev(2, "research", "done")]} />,
    );
    expect(container.textContent).toContain("Took 6 s");
    vi.useRealTimers();
  });
});

describe("the score meter", () => {
  it("fills to the score, kept between 0 and 100, and is hidden from screen readers", () => {
    const widths = [86, 140, -5].map((score) => {
      const { container } = render(<ScoreMeter score={score} />);
      const bar = container.firstElementChild as HTMLElement;
      expect(bar.getAttribute("aria-hidden")).toBe("true");
      return (bar.firstElementChild as HTMLElement).style.width;
    });
    expect(widths).toEqual(["86%", "100%", "0%"]);
  });
});
