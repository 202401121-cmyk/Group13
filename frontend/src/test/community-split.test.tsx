/**
 * US-42 (S6-20, contract 1.13.0): the results page shows a community split with both sides, each with the community
 * it came from, and says when one community alone talked about a product. Made-up products and communities only (the
 * contract's own example, changed here). Nothing here may call the server.
 */
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import searchExample from "@contracts/examples/search_result.json";
import { CommunityLine } from "@/components/results/ResultCard";
import { ResultsView } from "@/components/results/ResultsView";
import { resultFromSearch } from "@/lib/results/liveAdapter";
import type { CommunityRead, ResearchResult, RubricItem } from "@/lib/results/types";
import type { SearchResult } from "@/types/contracts/SearchResult";

vi.mock("@tanstack/react-router", () => ({
  Link: ({ children, className }: { children: ReactNode; className?: string }) => (
    <a href="/" className={className}>
      {children}
    </a>
  ),
}));

const rubric: RubricItem[] = [{ criterionId: "battery_life", title: "Battery life", weight: 8 }];
const NOVA = "prd_nova_book_14";
const ids = (n: number) =>
  Array.from({ length: n }, (_, i) => `clm_${String(i).padStart(12, "a")}`);

function view(community: string, stance: "positive" | "negative" | "mixed", mentions = 2) {
  return { community, stance, mentions, claim_ids: ids(mentions) as [string, ...string[]] };
}

/** The example result, with Nova Book 14 split on battery life and on general opinion, and agreed on keyboard. */
function withSplit(): SearchResult {
  const result = structuredClone(searchExample) as unknown as SearchResult;
  const nova = result.products.find((p) => p.product.id === NOVA)!;
  nova.community = {
    product_id: NOVA,
    label: "split",
    communities: ["r/developersIndia", "r/IndianGaming"],
    note: "Communities disagree on battery life: people in r/developersIndia like it, but people in r/IndianGaming do not.",
    criteria: [
      {
        criterion_key: "battery_life",
        label: "split",
        views: [view("r/developersIndia", "positive"), view("r/IndianGaming", "negative")],
      },
      {
        criterion_key: null,
        label: "split",
        views: [view("r/a", "positive"), view("r/b", "negative")],
      },
      {
        criterion_key: "keyboard",
        label: "consistent",
        views: [view("r/a", "positive"), view("r/b", "mixed")],
      },
    ],
  };
  return result;
}

let root: Root | null = null;

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
});

function mount(node: ReactNode) {
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  act(() => root!.render(node));
  return host;
}

describe("the live adapter carries what communities say", () => {
  it("keeps the label and note, and each split criterion with every community's side", () => {
    const out = resultFromSearch(withSplit(), rubric);
    const nova = out.products.find((p) => p.id === NOVA)!;
    expect(nova.community).toEqual({
      label: "split",
      note: expect.stringContaining("Communities disagree on battery life") as unknown as string,
      splits: [
        {
          criterion: "Battery life",
          sides: [
            { community: "r/developersIndia", stance: "positive" },
            { community: "r/IndianGaming", stance: "negative" },
          ],
        },
        {
          criterion: "General opinion",
          sides: [
            { community: "r/a", stance: "positive" },
            { community: "r/b", stance: "negative" },
          ],
        },
      ],
    });
  });

  it("gives null with no signal, and reads a result from before 1.13.0 with no criteria", () => {
    const old = structuredClone(searchExample) as unknown as SearchResult;
    const orion = old.products.find((p) => p.product.id === "prd_orion_play_15")!;
    delete (orion.community as Partial<NonNullable<typeof orion.community>>).criteria;
    const out = resultFromSearch(old, rubric);
    expect(out.products.find((p) => p.id === "prd_orion_play_15")!.community).toEqual({
      label: "single_source",
      note: "Only one community discussed it, so confidence is one step lower.",
      splits: [],
    });
    expect(out.products.find((p) => p.id === "prd_kestrel_slim_15")!.community).toBeNull();
    expect(out.products.find((p) => p.id === NOVA)!.community?.note).toBeNull();
  });
});

describe("the card shows the split", () => {
  const split: CommunityRead = {
    label: "split",
    note: null,
    splits: [
      {
        criterion: "Comfort",
        sides: [
          { community: "r/gym", stance: "positive" },
          { community: "r/running", stance: "negative" },
          { community: "gearforum.example", stance: "mixed" },
        ],
      },
    ],
  };

  it("names both sides, each with its community", () => {
    const host = mount(<CommunityLine community={split} name="Nova Buds" />);
    const section = host.querySelector(
      'section[aria-label="What communities say about Nova Buds"]',
    )!;
    expect(section.textContent).toContain("Communities disagree on Comfort");
    expect([...section.querySelectorAll("li")].map((li) => li.textContent)).toEqual([
      "r/gym: likes it",
      "r/running: doesn't like it",
      "gearforum.example: mixed views",
    ]);
  });

  it("says when one community alone talked about it, in the backend's words or its own", () => {
    const own = mount(
      <CommunityLine
        community={{ label: "single_source", note: "Only r/gym talked about it.", splits: [] }}
        name="A"
      />,
    );
    expect(own.textContent).toContain("Only r/gym talked about it.");
    act(() => root?.unmount());
    const plain = mount(
      <CommunityLine community={{ label: "single_source", note: null, splits: [] }} name="A" />,
    );
    expect(plain.textContent).toContain(
      "Only one community talked about it, so we are a step less sure.",
    );
  });

  it("shows the backend's sentence for a split with no criteria, or its own words", () => {
    const noted = mount(
      <CommunityLine
        community={{ label: "split", note: "Communities disagree on comfort.", splits: [] }}
        name="A"
      />,
    );
    expect(noted.textContent).toContain("Communities disagree on comfort.");
    expect(noted.querySelector("li")).toBeNull();
    act(() => root?.unmount());
    const plain = mount(
      <CommunityLine community={{ label: "split", note: null, splits: [] }} name="A" />,
    );
    expect(plain.textContent).toContain("Communities disagree about it.");
  });

  it("needs no line when communities agree", () => {
    const host = mount(
      <CommunityLine community={{ label: "consistent", note: null, splits: [] }} name="A" />,
    );
    expect(host.querySelector("[data-community]")).toBeNull();
  });

  it("appears on the results page inside the product's own card", () => {
    const result: ResearchResult = resultFromSearch(withSplit(), rubric);
    const host = mount(
      <ResultsView
        result={result}
        heading="Results for your laptop"
        sessionId="sess_000000000000000000000000"
      />,
    );
    const cards = [...host.querySelectorAll("article")];
    const nova = cards.find((a) => a.textContent?.includes("Nova Book 14"))!;
    expect(nova.querySelector("[data-community]")?.textContent).toContain(
      "r/IndianGaming: doesn't like it",
    );
    expect(cards.filter((a) => a.querySelector("[data-community]"))).toHaveLength(2); // Nova split, Orion single
  });
});
