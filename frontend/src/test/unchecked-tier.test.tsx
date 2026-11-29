/**
 * US-31 and US-23 (S6-2, D-103): the unchecked tier. A product decide ranked but couldn't check against every
 * must-have comes after every checked product, under "Not checked yet", with what it couldn't check beside its price,
 * and never as the best match. The browser's re-rank and re-filter keep the tier as decide does. Made-up products only
 * (the mock scenarios and the contract's own examples). Nothing here may call the server.
 */
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import decisionWithTier from "@contracts/examples/decision_with_unchecked_tier.json";
import searchExample from "@contracts/examples/search_result.json";
import { ResultsView } from "@/components/results/ResultsView";
import { resultFromSearch } from "@/lib/results/liveAdapter";
import { buildMockResult } from "@/lib/results/mockResults";
import { NO_PRICE } from "@/lib/results/mockRerank";
import { originalChoices, originalGroups, outcome, type Choices } from "@/lib/results/rerank";
import { gapBehind, leaderScore, sameReasons } from "@/lib/results/view";
import type {
  CheckedRead,
  RerankData,
  ResearchInput,
  ResearchResult,
  RubricItem,
} from "@/lib/results/types";
import type { SearchResult } from "@/types/contracts/SearchResult";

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
  rubric: [
    { criterionId: "cpu", title: "CPU speed", weight: 8 },
    { criterionId: "battery", title: "Battery life", weight: 6 },
    { criterionId: "keys", title: "Key comfort", weight: 4 },
  ],
  mustHaves: [],
  exclusions: [],
};

// --- the re-rank and re-filter (rerank.ts) -------------------------------------------------------------------------

function read(
  attribute: string,
  values: (number | boolean)[],
  unit: string | null = null,
): CheckedRead {
  return {
    attribute,
    state: values.length ? "known" : "unknown",
    values,
    unit,
    anyVersion: false,
    fromNames: 0,
  };
}

const scores = (id: string, a: number, b: number) => ({
  productId: id,
  contributions: [
    { criterionKey: "a", score: a, state: "known" },
    { criterionKey: "b", score: b, state: "known" },
  ],
});

/**
 * X and Y checked (Y the lower score); Z and W in the tier, no price found, Z scoring above every checked product;
 * H held as "can't tell" with no score (the tier can't hold it); a touchscreen rule switched off, X's unknown.
 */
function data(): RerankData {
  return {
    weights: [
      { criterionId: "a", title: "A", weight: 5 },
      { criterionId: "b", title: "B", weight: 5 },
    ],
    scored: [scores("X", 8, 7), scores("Y", 6, 6)],
    tier: [
      { ...scores("Z", 9, 9), reasons: [NO_PRICE], attributes: ["price_inr"] },
      { ...scores("W", 3, 4), reasons: [NO_PRICE], attributes: ["price_inr"] },
    ],
    budget: { min: null, max: 70000, currency: "INR" },
    rules: [
      {
        id: "touch",
        attribute: "has_touchscreen",
        operator: "==",
        value: true,
        unit: null,
        sourceText: "with a touchscreen",
        active: false,
      },
    ],
    checked: {
      X: [read("price_inr", [60000], "INR"), read("has_touchscreen", [])],
      Y: [read("price_inr", [50000], "INR"), read("has_touchscreen", [true])],
      Z: [read("price_inr", []), read("has_touchscreen", [true])],
      W: [read("price_inr", []), read("has_touchscreen", [true])],
      H: [read("price_inr", []), read("has_touchscreen", [true])],
    },
    exclusions: [],
    held: [{ productId: "H", group: "cant_tell", reasons: [NO_PRICE] }],
    others: [],
    canRefilter: true,
  };
}

function change(d: RerankData, edit: (c: Choices) => void): Choices {
  const c = structuredClone(originalChoices(d));
  edit(c);
  return c;
}

const ids = (rows: { productId: string }[]) => rows.map((r) => r.productId);

describe("the re-rank keeps the tier as decide does", () => {
  it("at decide's own choices: the checked products, then the tier in its order, with its reasons", () => {
    const o = outcome(data(), originalChoices(data()));
    expect(o.changed).toBe(false);
    expect(ids(o.shown)).toEqual(["X", "Y"]);
    expect(ids(o.tier)).toEqual(["Z", "W"]); // Z scores above X, but it is below every checked product
    expect(o.tier.map((t) => [t.reasons, t.attribute, t.move])).toEqual([
      [[NO_PRICE], "price_inr", 0],
      [[NO_PRICE], "price_inr", 0],
    ]);
    expect(o.cantTell).toEqual([{ productId: "H", reasons: [NO_PRICE], attribute: "price_inr" }]);
    expect(o.filteredOut).toEqual([]);
    expect(o.hint).toBeNull();
  });

  it("reads a tier product back as decide's filter did: can't tell, with the same reasons", () => {
    expect(originalGroups(data())["Z"]).toEqual({
      group: "cant_tell",
      reasons: [NO_PRICE],
      attribute: "price_inr",
    });
  });

  it("with new weights, each tier is scored on its own and the tier stays below", () => {
    const d = data();
    const o = outcome(
      d,
      change(d, (c) => {
        c.weights = { a: 0, b: 10 };
      }),
    );
    expect(ids(o.shown)).toEqual(["X", "Y"]);
    expect(o.shown.map((r) => r.score)).toEqual([70, 60]);
    expect(ids(o.tier)).toEqual(["Z", "W"]);
    expect(o.tier.map((r) => r.score)).toEqual([90, 40]);
  });

  it("a tie in the tier's new score keeps decide's order, and moves count from decide's whole order", () => {
    const d = data();
    d.tier = [
      { ...scores("Z", 4, 9), reasons: [NO_PRICE], attributes: ["price_inr"] },
      { ...scores("W", 9, 4), reasons: [NO_PRICE], attributes: ["price_inr"] },
    ];
    const tied = outcome(
      d,
      change(d, (c) => {
        c.weights = { a: 1, b: 1 };
      }),
    );
    expect(ids(tied.tier)).toEqual(["Z", "W"]);
    const flipped = outcome(
      d,
      change(d, (c) => {
        c.weights = { a: 10, b: 0 };
      }),
    );
    expect(ids(flipped.tier)).toEqual(["W", "Z"]);
    expect(flipped.tier.map((r) => r.move)).toEqual([1, -1]);
  });

  it("with no budget, a product held only by its price is checked: it joins the others by score", () => {
    const d = data();
    const o = outcome(
      d,
      change(d, (c) => {
        c.budget = null;
      }),
    );
    expect(o.tier).toEqual([]);
    expect(ids(o.shown)).toEqual(["Z", "X", "Y", "W"]);
    expect(o.shown.map((r) => r.move)).toEqual([2, -1, -1, 0]);
    expect(o.letIn).toEqual(["H"]); // held with no score: let in, unscored (P-47)
  });

  it("a rule a checked product can't be checked on moves it into the tier, with that rule's reason", () => {
    const d = data();
    const o = outcome(
      d,
      change(d, (c) => {
        c.rulesOn = { touch: true };
      }),
    );
    expect(ids(o.shown)).toEqual(["Y"]);
    expect(ids(o.tier)).toEqual(["Z", "X", "W"]); // scored on its own, as decide would
    const x = o.tier.find((r) => r.productId === "X")!;
    expect(x.attribute).toBe("has_touchscreen");
    expect(x.reasons.join(" ")).toContain('"with a touchscreen"');
    expect(x.move).toBe(-2); // from 1st to 3rd
  });

  it("a known failure still takes a tier product out", () => {
    const d = data();
    d.checked["Z"] = [read("price_inr", []), read("has_touchscreen", [false])];
    const o = outcome(
      d,
      change(d, (c) => {
        c.rulesOn = { touch: true };
      }),
    );
    expect(ids(o.tier)).not.toContain("Z");
    expect(o.filteredOut.map((h) => h.productId)).toEqual(["Z"]);
  });

  it("with nothing checked, the tier stands alone and the hint names the change that would help", () => {
    const d = data();
    d.scored = [];
    delete d.checked["X"];
    delete d.checked["Y"];
    const o = outcome(d, originalChoices(d));
    expect(o.shown).toEqual([]);
    expect(ids(o.tier)).toEqual(["Z", "W"]);
    expect(o.hint).toBe("Removing your ₹70,000 budget would let 3 products through.");
  });

  it("with every weight at 0, the tier keeps decide's order and no new score", () => {
    const d = data();
    const o = outcome(
      d,
      change(d, (c) => {
        c.weights = { a: 0, b: 0 };
      }),
    );
    expect(o.allZero).toBe(true);
    expect(o.tier.map((r) => [r.productId, r.score])).toEqual([
      ["Z", null],
      ["W", null],
    ]);
  });

  it("a tier it can't score on the new weights goes back to can't tell, as decide's does", () => {
    const d = data();
    // W has no score on any criterion: decide can't rank the tier on these weights
    d.tier[1] = {
      ...d.tier[1]!,
      contributions: d.tier[1]!.contributions.map((c) => ({ ...c, score: null, state: "unknown" })),
    };
    const o = outcome(
      d,
      change(d, (c) => {
        c.weights = { a: 0, b: 10 };
      }),
    );
    expect(o.tier).toEqual([]);
    expect(ids(o.cantTell)).toEqual(["Z", "W", "H"]);
    expect(ids(o.shown)).toEqual(["X", "Y"]);
  });

  it("a result that can't be re-filtered keeps decide's tier as it is", () => {
    const d = { ...data(), canRefilter: false };
    const o = outcome(
      d,
      change(d, (c) => {
        c.budget = null;
        c.weights = { a: 10, b: 0 };
      }),
    );
    expect(ids(o.shown)).toEqual(["X", "Y"]);
    expect(ids(o.tier)).toEqual(["Z", "W"]);
    expect(o.tier[0]!.reasons).toEqual([NO_PRICE]);
    expect(o.tier[0]!.attribute).toBeNull(); // decide's group stands; it names no attribute
  });
});

describe("the page's helpers for a changed view", () => {
  it("measures from the first product with a score, checked or the tier's", () => {
    expect(leaderScore([{ score: null }, { score: 71.5 }, { score: 90 }])).toBe(71.5);
    expect(leaderScore([{ score: null }])).toBeNull();
    expect(leaderScore([])).toBeNull();
  });

  it("gives the gap to 2 places, never below 0, and none without both scores", () => {
    expect(gapBehind(80, 71.456)).toBe(8.54);
    expect(gapBehind(70, 75)).toBe(0);
    expect(gapBehind(null, 70)).toBeNull();
    expect(gapBehind(80, null)).toBeNull();
    expect(gapBehind(80, undefined)).toBeNull();
  });

  it("keeps the card's own reasons when the words are the same, so its body isn't drawn again", () => {
    const kept = [NO_PRICE];
    expect(sameReasons(kept, [NO_PRICE])).toBe(kept);
    const now = ["We couldn't find its RAM"];
    expect(sameReasons(kept, now)).toBe(now);
    const two = [NO_PRICE, "We couldn't find its RAM"];
    expect(sameReasons(kept, two)).toBe(two);
    expect(sameReasons(undefined, now)).toBe(now);
  });
});

// --- the live adapter --------------------------------------------------------------------------------------------

const rubric: RubricItem[] = (searchExample as unknown as SearchResult).request.rubric.weights.map(
  (w) => ({ criterionId: w.key, title: w.key, weight: w.weight }),
);

function withTier(): SearchResult {
  const result = structuredClone(searchExample) as unknown as SearchResult;
  result.decision = structuredClone(decisionWithTier) as unknown as SearchResult["decision"];
  return result;
}

describe("the live adapter carries the tier", () => {
  it("each product says what it couldn't check, and the re-rank data holds the tier apart", () => {
    const out = resultFromSearch(withTier(), rubric);
    const vela = out.products.find((p) => p.id === "prd_vela_pro_14")!;
    expect(vela.unchecked).toEqual(["ram_gb"]);
    expect(vela.uncheckedReasons).toEqual(["We couldn't confirm it has at least 16 GB RAM"]);
    expect(vela.label).toBeNull();
    expect(
      out.products.filter((p) => p.id !== vela.id).every((p) => p.unchecked?.length === 0),
    ).toBe(true);
    const data = out.rerank!;
    expect(ids(data.scored)).toEqual([
      "prd_nova_book_14",
      "prd_kestrel_slim_15",
      "prd_orion_play_15",
    ]);
    expect(data.tier.map((t) => [t.productId, t.reasons, t.attributes])).toEqual([
      ["prd_vela_pro_14", ["We couldn't confirm it has at least 16 GB RAM"], ["ram_gb"]],
    ]);
    const own = decisionWithTier.ranked[3]!.contributions[0]!;
    expect(data.tier[0]!.contributions[0]).toEqual({
      criterionKey: own.criterion_key,
      score: own.score,
      state: own.state,
    });
    expect(ids(data.held)).toEqual(["prd_aurora_air_13"]);
    const o = outcome(data, originalChoices(data));
    expect(ids(o.tier)).toEqual(["prd_vela_pro_14"]);
    expect(o.cantTell).toEqual([]);
  });

  it("a saved result from before 1.12.0, with neither field, reads every ranked product as checked", () => {
    const old = structuredClone(searchExample) as unknown as SearchResult;
    for (const r of old.decision!.ranked) {
      delete (r as Partial<typeof r>).unchecked;
      delete (r as Partial<typeof r>).unchecked_reasons;
    }
    const out = resultFromSearch(old, rubric);
    expect(out.products.every((p) => p.unchecked?.length === 0)).toBe(true);
    expect(out.rerank!.tier).toEqual([]);
    expect(out.rerank!.scored).toHaveLength(old.decision!.ranked.length);
  });
});

// --- the results page ----------------------------------------------------------------------------------------------

let root: Root | null = null;
let fetchSpy: ReturnType<typeof vi.fn>;

beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

beforeEach(() => {
  fetchSpy = vi.fn(() => Promise.reject(new Error("no request may be made")));
  vi.stubGlobal("fetch", fetchSpy);
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
  expect(fetchSpy).not.toHaveBeenCalled();
  vi.unstubAllGlobals();
});

function render(result: ResearchResult) {
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  act(() =>
    root!.render(
      <ResultsView result={result} heading="Results for your laptop" sessionId={input.sessionId} />,
    ),
  );
}

/** The results' own section headings (not the "Change what matters" panel's). */
const headings = () =>
  [...document.querySelectorAll("h2")]
    .map((h) => h.textContent?.trim())
    .filter((h) => h !== "Change what matters");
const listNamed = (name: string) => document.querySelector(`ol[aria-label="${name}"]`);
const namesIn = (list: Element | null) =>
  [...(list?.querySelectorAll("article") ?? [])].map(
    (a) => document.getElementById(a.getAttribute("aria-labelledby") ?? "")?.textContent ?? "",
  );
const cardOf = (name: string) =>
  [...document.querySelectorAll("article")].find((a) =>
    document.getElementById(a.getAttribute("aria-labelledby") ?? "")?.textContent?.includes(name),
  )!;

async function until<T>(find: () => T | null | undefined): Promise<T> {
  for (let i = 0; i < 300; i++) {
    const found = find();
    if (found) return found;
    await act(async () => new Promise((resolve) => setTimeout(resolve, 10)));
  }
  throw new Error("it never appeared");
}

function field(label: string): HTMLInputElement | null {
  const l = [...document.querySelectorAll("label")].find((x) => x.textContent?.trim() === label);
  return l ? (document.getElementById(l.htmlFor) as HTMLInputElement | null) : null;
}

function type(label: string, value: string) {
  const target = field(label)!;
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  act(() => {
    setter.call(target, value);
    target.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

describe("the results page shows the tier", () => {
  it("lists the checked products first, then the tier under its own heading, ranked on, with no badge", () => {
    render(buildMockResult(input, "unchecked-tier"));
    expect(headings()).toEqual(["Best match", "Other options", "Not checked yet"]);
    const tier = listNamed("Not checked yet")!;
    expect(namesIn(tier)).toEqual(["Rank 3: Sample laptop C", "Rank 4: Sample laptop D"]);
    expect(tier.getAttribute("start")).toBe("3");
    expect(tier.closest("section")!.getAttribute("aria-labelledby")).toBe("not-checked-title");
    expect(document.body.textContent).toContain(
      "We couldn't check these against all your must-haves, so they're ranked below the rest.",
    );
    expect(tier.textContent).not.toMatch(/Best match|Runner-up/);
    expect(namesIn(listNamed("Best match"))).toEqual(["Rank 1: Sample laptop A"]);
  });

  it("each tier card shows what we couldn't check beside its price, and is described by it", () => {
    render(buildMockResult(input, "unchecked-tier"));
    const card = cardOf("Sample laptop C");
    const line = card.querySelector("[data-unchecked]")!;
    expect(line.textContent).toBe("Not checked: We couldn't find its price.");
    expect(card.getAttribute("aria-describedby")).toBe(line.id);
    expect(document.getElementById(line.id)).toBe(line);
    // Beside the price: in the store offers, with no price, and never "within budget"
    const offers = line.closest("section")!;
    expect(offers.getAttribute("aria-label")).toBe("Store offers for Sample laptop C");
    expect(offers.textContent).toContain("No price found");
    expect(card.textContent).not.toMatch(/within (your )?budget/i);
    expect(cardOf("Sample laptop A").querySelector("[data-unchecked]")).toBeNull();
    expect(cardOf("Sample laptop A").hasAttribute("aria-describedby")).toBe(false);
  });

  it("with nothing checked: no best match, the tier alone, and the note saying why", () => {
    render(buildMockResult(input, "all-unchecked"));
    expect(headings()).toEqual(["Not checked yet"]);
    expect(namesIn(listNamed("Not checked yet"))).toEqual([
      "Rank 1: Sample laptop A",
      "Rank 2: Sample laptop B",
      "Rank 3: Sample laptop C",
    ]);
    expect(document.body.textContent).toContain("so none is called the best match");
    expect(document.body.textContent).not.toContain("Best match");
    expect(document.querySelector("[aria-live]")!.textContent).toBe(
      "Results ready. 3 options. None could be checked against all your must-haves.",
    );
  });

  it("a re-rank keeps the tier below, says how each moved, and never gives it a badge", async () => {
    render(buildMockResult(input, "unchecked-tier"));
    act(() =>
      [...document.querySelectorAll("button")]
        .find((b) => b.textContent?.trim() === "Change what matters")!
        .click(),
    );
    await until(() => field("CPU speed, from 0 to 10"));
    type("CPU speed, from 0 to 10", "0");
    type("Battery life, from 0 to 10", "0");
    type("Key comfort, from 0 to 10", "10");
    const tier = listNamed("Not checked yet")!;
    expect(namesIn(tier).map((n) => n.replace(/^Rank \d+: /, ""))).toEqual([
      "Sample laptop D",
      "Sample laptop C",
    ]);
    expect(namesIn(tier).map((n) => n.match(/^Rank (\d+)/)?.[1])).toEqual(["3", "4"]);
    const moves = [...tier.querySelectorAll("[data-move]")].map((m) =>
      m.textContent?.replace("Since your original priorities: ", ""),
    );
    expect(moves).toEqual(["Up 1", "Down 1"]);
    expect(tier.textContent).not.toMatch(/Best match|Runner-up|chance of ranking first/);
    expect(cardOf("Sample laptop D").querySelector("[data-unchecked]")!.textContent).toBe(
      "Not checked: We couldn't find its price.",
    );
    expect(namesIn(listNamed("Best match")).map((n) => n.replace(/^Rank \d+: /, ""))).toHaveLength(
      1,
    );
  });

  it("a budget below every checked price leaves the tier alone, with the hint; going back restores it", async () => {
    render(buildMockResult(input, "unchecked-tier"));
    act(() =>
      [...document.querySelectorAll("button")]
        .find((b) => b.textContent?.trim() === "Change what matters")!
        .click(),
    );
    await until(() => field("CPU speed, from 0 to 10"));
    type("Budget up to (₹)", "50000");
    expect(headings()).toEqual(["Not checked yet"]); // no price, so a budget can't take them out
    expect(namesIn(listNamed("Not checked yet")).map((n) => n.replace(/^Rank \d+: /, ""))).toEqual([
      "Sample laptop C",
      "Sample laptop D",
    ]);
    expect(document.body.textContent).toContain("Removing your ₹50,000 budget would let");
    expect(document.querySelector("[aria-live]")!.textContent).toBe(
      "None could be checked against these must-haves. 2 not checked yet.",
    );
    act(() =>
      [...document.querySelectorAll("button")]
        .find((b) => b.textContent?.trim() === "Back to my original priorities")!
        .click(),
    );
    expect(headings()).toEqual(["Best match", "Other options", "Not checked yet"]);
  });
  it("switching off the rule a tier product couldn't be checked on ranks it with the checked ones", async () => {
    const live = resultFromSearch(withTier(), rubric);
    render(live);
    expect(headings()).toContain("Not checked yet");
    act(() =>
      [...document.querySelectorAll("button")]
        .find((b) => b.textContent?.trim() === "Change what matters")!
        .click(),
    );
    await until(() => document.querySelector("label input[type=checkbox]"));
    const rule = [...document.querySelectorAll("label")].find((l) =>
      l.textContent?.includes("at least 16 GB RAM"),
    )!;
    act(() => rule.querySelector("input")!.click());
    expect(headings()).not.toContain("Not checked yet");
    const vela = cardOf("Vela Pro 14");
    expect(vela.querySelector("[data-unchecked]")).toBeNull();
    expect(vela.hasAttribute("aria-describedby")).toBe(false);
    const checkedNames = [
      ...namesIn(listNamed("Best match")),
      ...namesIn(listNamed("Other options")),
    ];
    expect(checkedNames.some((n) => n.endsWith("Vela Pro 14"))).toBe(true);
    expect(checkedNames).toHaveLength(4); // ranked with the three checked products, by its new score
  });

  it("checked products with no score stay listed after a change, above the scored tier", async () => {
    const result = buildMockResult(input, "unchecked-tier");
    for (const p of result.products.slice(0, 2)) p.score = null;
    result.rerank = {
      ...result.rerank!,
      scored: result.rerank!.scored.map((s) => ({
        ...s,
        contributions: s.contributions.map((c) => ({ ...c, score: null, state: "unknown" })),
      })),
    };
    render(result);
    act(() =>
      [...document.querySelectorAll("button")]
        .find((b) => b.textContent?.trim() === "Change what matters")!
        .click(),
    );
    await until(() => field("CPU speed, from 0 to 10"));
    type("Key comfort, from 0 to 10", "10");
    expect(headings()).toEqual(["Found, not ranked", "Not checked yet"]);
    expect(document.body.textContent).not.toContain("No option matches these must-haves.");
  });

  it("with nothing checked, a change still measures each tier product from the top score", async () => {
    render(buildMockResult(input, "all-unchecked"));
    act(() =>
      [...document.querySelectorAll("button")]
        .find((b) => b.textContent?.trim() === "Change what matters")!
        .click(),
    );
    await until(() => field("CPU speed, from 0 to 10"));
    type("Key comfort, from 0 to 10", "10");
    const tier = listNamed("Not checked yet")!;
    const gaps = [...tier.querySelectorAll("article")].map((a) =>
      /points behind the top score/.test(a.textContent ?? ""),
    );
    expect(gaps).toEqual([false, true, true]);
  });
  it("a reason that ends a sentence keeps its own full stop, and each reason is read", () => {
    const result = buildMockResult(input, "unchecked-tier");
    result.products[2] = {
      ...result.products[2]!,
      uncheckedReasons: ["We couldn't find its price.", "We couldn't find its RAM"],
    };
    render(result);
    expect(cardOf("Sample laptop C").querySelector("[data-unchecked]")!.textContent).toBe(
      "Not checked: We couldn't find its price. We couldn't find its RAM.",
    );
  });

  it("a result that can't be re-filtered keeps decide's tier and its words after a change", async () => {
    const result = buildMockResult(input, "unchecked-tier");
    result.rerank = { ...result.rerank!, canRefilter: false };
    render(result);
    act(() =>
      [...document.querySelectorAll("button")]
        .find((b) => b.textContent?.trim() === "Change what matters")!
        .click(),
    );
    await until(() => field("CPU speed, from 0 to 10"));
    type("Key comfort, from 0 to 10", "10");
    expect(headings()).toEqual(["Best match", "Other options", "Not checked yet"]);
    expect(cardOf("Sample laptop D").querySelector("[data-unchecked]")!.textContent).toBe(
      "Not checked: We couldn't find its price.",
    );
  });

  it("a tier product with no card is left out of the changed list, never invented", async () => {
    const result = buildMockResult(input, "unchecked-tier");
    result.products = result.products.filter((p) => p.name !== "Sample laptop D");
    render(result);
    act(() =>
      [...document.querySelectorAll("button")]
        .find((b) => b.textContent?.trim() === "Change what matters")!
        .click(),
    );
    await until(() => field("CPU speed, from 0 to 10"));
    type("Key comfort, from 0 to 10", "10");
    expect(namesIn(listNamed("Not checked yet")).map((n) => n.replace(/^Rank \d+: /, ""))).toEqual([
      "Sample laptop C",
    ]);
  });

  it("with every weight at 0, the tier keeps decide's scores, and one with none says so", async () => {
    const result = buildMockResult(input, "all-unchecked");
    result.products[2] = { ...result.products[2]!, score: null };
    render(result);
    act(() =>
      [...document.querySelectorAll("button")]
        .find((b) => b.textContent?.trim() === "Change what matters")!
        .click(),
    );
    await until(() => field("CPU speed, from 0 to 10"));
    for (const name of ["CPU speed", "Battery life", "Key comfort"])
      type(`${name}, from 0 to 10`, "0");
    const tier = listNamed("Not checked yet")!;
    const scores = [...tier.querySelectorAll("article")].map(
      (a) => a.textContent?.match(/Score (\d+)|No score/)?.[0],
    );
    expect(scores).toEqual(["Score 88", "Score 74", "No score"]);
  });
});
