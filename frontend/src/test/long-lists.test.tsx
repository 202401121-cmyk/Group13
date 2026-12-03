/**
 * US-31 and US-33: long lists stay readable. Many tied names are given in short, products in the unchecked tier are
 * never called tied, and that list starts short, with a button for the rest. Made-up products only.
 */
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ResultsView } from "@/components/results/ResultsView";
import { buildMockResult } from "@/lib/results/mockResults";
import type { ResearchInput, ResearchResult } from "@/lib/results/types";
import { namesInShort } from "@/lib/text";

vi.mock("@tanstack/react-router", () => ({
  Link: ({ children, className }: { children: ReactNode; className?: string }) => (
    <a href="/" className={className}>
      {children}
    </a>
  ),
}));

const input: ResearchInput = {
  sessionId: "sess_000000000000000000000000",
  category: "laptop",
  rubric: [{ criterionId: "cpu", title: "CPU speed", weight: 8 }],
  mustHaves: [],
  exclusions: [],
};

let root: Root | null = null;

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
});

/** A result whose unchecked tier holds `count` products, all on one rank. */
function longTier(count: number): ResearchResult {
  const base = buildMockResult(input, "all-unchecked");
  const first = base.products[0]!;
  const products = Array.from({ length: count }, (_, i) => ({
    ...first,
    id: `made-up-${i}`,
    name: `Made-up laptop ${i + 1}`,
    rank: 1,
  }));
  return { ...base, products };
}

function render(result: ResearchResult) {
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  act(() =>
    root!.render(
      <ResultsView result={result} heading="Results for your laptop" sessionId={input.sessionId} />,
    ),
  );
}

const cards = () => document.querySelectorAll('ol[aria-label="Not checked yet"] article').length;
const button = (text: string) =>
  [...document.querySelectorAll("button")].find((b) => b.textContent === text);

describe("names in short", () => {
  it("gives up to four names in full", () => {
    expect(namesInShort(["A", "B", "C", "D"])).toBe("A, B, C and D");
  });

  it("gives three of a longer list and counts the rest", () => {
    expect(namesInShort(["A", "B", "C", "D", "E"])).toBe("A, B, C and 2 others");
  });
});

describe("a long unchecked tier", () => {
  it("starts with five, shows all on request, and goes back", () => {
    render(longTier(8));
    expect(cards()).toBe(5);
    const more = button("Show all 8 not checked yet")!;
    expect(more.getAttribute("aria-expanded")).toBe("false");
    act(() => more.click());
    expect(cards()).toBe(8);
    act(() => button("Show fewer")!.click());
    expect(cards()).toBe(5);
  });

  it("calls none of them tied", () => {
    render(longTier(8));
    expect(document.body.textContent).not.toContain("Tied with");
    expect(document.querySelector('section[aria-label="Too close to call"]')).toBeNull();
  });

  it("shows a short tier whole, with no button", () => {
    render(longTier(3));
    expect(cards()).toBe(3);
    expect(button("Show all 3 not checked yet")).toBeUndefined();
  });
});
