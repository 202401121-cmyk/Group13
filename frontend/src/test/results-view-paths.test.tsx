/**
 * The results page's view (US-21, US-23, US-31) in the cases the other results tests don't reach: the "Where this
 * comes from" drawer opened from a card and from a sentence, a change of priorities that names products the result
 * doesn't hold, a comparison that keeps its picks, and the notices for a search that couldn't finish, was stopped
 * late, is partial or needs a must-have loosened. "Change what matters" is a stand-in that reports the outcome the
 * test gives it; the evidence route is a fake the test answers. Made-up products only.
 */
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ResultsView } from "@/components/results/ResultsView";
import { LLM_UNAVAILABLE_TEXT } from "@/components/results/primitives";
import { buildMockResult } from "@/lib/results/mockResults";
import type { Outcome } from "@/lib/results/rerank";
import type {
  ClaimView,
  EvidenceView,
  ProductResult,
  ResearchInput,
  ResearchResult,
} from "@/lib/results/types";

/** The stand-in "Change what matters": it hands the page's onOutcome to the test. */
const panel = vi.hoisted(() => ({ report: null as null | ((o: unknown) => void) }));
/** The evidence route: each call waits for the test's answer. */
const evidence = vi.hoisted(() => ({
  calls: [] as { args: unknown[]; answer: (e: unknown) => void }[],
}));

vi.mock("@/components/results/RerankPanel", () => ({
  default: ({ onOutcome }: { onOutcome: (o: unknown) => void }) => {
    panel.report = onOutcome;
    return <p>Change what matters, stand-in</p>;
  },
}));

vi.mock("@/lib/results/controller", async (original) => ({
  ...(await original<typeof import("@/lib/results/controller")>()),
  sourcesFor: (...args: unknown[]) =>
    new Promise((resolve) => {
      evidence.calls.push({ args, answer: resolve });
    }),
}));

/** "Download CSV": what it was asked to write (US-37). */
const csv = vi.hoisted(() => ({ products: null as null | { name: string }[] }));
vi.mock("@/lib/results/csv", () => ({
  downloadCsv: (products: { name: string }[]) => {
    csv.products = products;
  },
}));

vi.mock("@tanstack/react-router", () => ({
  Link: ({
    to,
    params,
    children,
    className,
  }: {
    to: string;
    params?: { sessionId: string };
    children: ReactNode;
    className?: string;
  }) => (
    <a href={params ? to.replace("$sessionId", params.sessionId) : to} className={className}>
      {children}
    </a>
  ),
}));

const SID = "sess_000000000000000000000000";
const input: ResearchInput = {
  sessionId: SID,
  category: "laptop",
  rubric: [
    { criterionId: "cpu", title: "CPU speed", weight: 8 },
    { criterionId: "battery", title: "Battery life", weight: 6 },
  ],
  mustHaves: [],
  exclusions: [],
};

let root: Root | null = null;

beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

beforeEach(() => {
  panel.report = null;
  evidence.calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.reject(new Error("no request may be made"))),
  );
  // jsdom has no modal dialogs: a stand-in that opens and closes as a browser's does, with its "close" event.
  Object.defineProperty(HTMLDialogElement.prototype, "open", {
    configurable: true,
    get(this: HTMLDialogElement) {
      return this.hasAttribute("open");
    },
  });
  HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function (this: HTMLDialogElement) {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
  delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).showModal;
  delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).close;
  delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).open;
});

function render(result: ResearchResult, props: Partial<Parameters<typeof ResultsView>[0]> = {}) {
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  act(() =>
    root!.render(
      <ResultsView result={result} heading="Results for your laptop" sessionId={SID} {...props} />,
    ),
  );
  return host;
}

/** Waits for something a lazily loaded part shows. */
async function until<T>(find: () => T | null | undefined): Promise<T> {
  for (let i = 0; i < 300; i++) {
    const found = find();
    if (found) return found;
    await act(async () => new Promise((resolve) => setTimeout(resolve, 10)));
  }
  throw new Error("it never appeared");
}

const buttonNamed = (name: string) =>
  [...document.querySelectorAll("button")].find(
    (b) => (b.getAttribute("aria-label") ?? b.textContent?.trim()) === name,
  );
const cards = () => [...document.querySelectorAll("article")];
const nameOf = (card: Element) =>
  document.getElementById(card.getAttribute("aria-labelledby") ?? "")?.textContent ?? "";
const announced = () => document.querySelector('p.sr-only[aria-live="polite"]')?.textContent;
const sectionNamed = (label: string) => document.querySelector(`[aria-label="${label}"]`);

async function openPanel() {
  act(() => buttonNamed("Change what matters")!.click());
  await until(() => panel.report);
}

function report(o: Outcome | null) {
  act(() => panel.report!(o));
}

const outcome = (over: Partial<Outcome>): Outcome => ({
  changed: true,
  allZero: false,
  shown: [],
  tier: [],
  letIn: [],
  filteredOut: [],
  cantTell: [],
  hint: null,
  ...over,
});

describe("where this comes from, opened from the results", () => {
  const claim: ClaimView = {
    claimId: "clm_1",
    side: "supporting",
    quote: "lasts a full working day",
    quoteWithheld: null,
    source: {
      id: "src_1",
      name: "example-reviews.in",
      typeLabel: "Review",
      url: "https://example-reviews.in/a",
      dateLabel: null,
    },
  };

  function withSources(): ResearchResult {
    const result = buildMockResult(input, "success");
    const [a] = result.products;
    a!.criteria = a!.criteria.map((c) => ({ ...c, claims: [claim] }));
    a!.explanationParts = [{ text: "It lasts all day.", claims: [claim] }];
    return { ...result, searchId: "srch_1" };
  }

  const drawer = () => document.querySelector("dialog");

  it("asks the route for a value's sources, shows them, and Close gives focus back to the button", async () => {
    const result = withSources();
    const a = result.products[0]!;
    render(result);
    const opener = buttonNamed(`Where this comes from: ${a.criteria[0]!.label}`)!;
    opener.focus();
    act(() => opener.click());
    expect(drawer()?.open).toBe(true);
    expect(drawer()?.querySelector('[role="status"]')?.textContent).toContain(
      "Loading the sources...",
    );
    expect(evidence.calls).toHaveLength(1);
    expect(evidence.calls[0]!.args.slice(0, 3)).toEqual([
      "srch_1",
      a.id,
      a.criteria[0]!.criterionId,
    ]);

    const answer: EvidenceView = {
      state: "verified",
      claims: [claim],
      withheldReason: null,
      from: "route",
    };
    await act(async () => evidence.calls[0]!.answer(answer));
    expect(drawer()?.querySelector("blockquote")?.textContent).toBe("“lasts a full working day”");

    act(() => buttonNamed("Close")!.click());
    expect(drawer()).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("drops an answer that arrives after the drawer was closed", async () => {
    const result = withSources();
    render(result);
    act(() =>
      buttonNamed(`Where this comes from: ${result.products[0]!.criteria[0]!.label}`)!.click(),
    );
    act(() => buttonNamed("Close")!.click());
    await act(async () =>
      evidence.calls[0]!.answer({
        state: "verified",
        claims: [],
        withheldReason: null,
        from: "route",
      }),
    );
    expect(drawer()).toBeNull();
  });

  it("a sentence's sources open at once from the claims already on the page", () => {
    render(withSources());
    act(() => buttonNamed("Sentence 1 sources: It lasts all day.")!.click());
    expect(evidence.calls).toEqual([]);
    expect(drawer()?.querySelector("h2")?.textContent).toBe(
      "It lasts all day.: where this comes from",
    );
    expect(drawer()?.querySelector("blockquote")?.textContent).toBe("“lasts a full working day”");
    expect(drawer()?.querySelector('[role="status"]')).toBeNull();
  });
});

describe("a change of priorities, at its edges", () => {
  it("skips a product the result doesn't hold, and names an unknown held product by its id", async () => {
    const result = buildMockResult(input, "success");
    const [a, b, c] = result.products as [ProductResult, ProductResult, ProductResult];
    render(result);
    await openPanel();
    report(
      outcome({
        shown: [
          { productId: b.id, score: 81, move: 1 },
          { productId: a.id, score: 60, move: -1 },
          { productId: "prd_ghost", score: 50, move: 0 },
        ],
        tier: [
          {
            productId: "prd_ghost_tier",
            score: 50,
            move: 0,
            reasons: ["We couldn't find its price"],
            attribute: "price_inr",
          },
        ],
        letIn: ["prd_ghost_letin"],
        filteredOut: [{ productId: "prd_gone", reasons: ["Too heavy", "Too dear"] }],
        cantTell: [
          { productId: c.id, reasons: ["We couldn't find its RAM"], attribute: null },
          {
            productId: "prd_other",
            reasons: ["We couldn't find its port"],
            attribute: "usb_c_ports",
          },
        ],
      }),
    );
    expect(cards().map(nameOf)).toEqual([`Rank 1: ${b.name}`, `Rank 2: ${a.name}`]);
    expect(announced()).toBe(`List changed. ${b.name} is first.`);
    expect(document.body.textContent).toContain("Left out (1)");
    const leftOutBox = [...document.querySelectorAll("details")].find(
      (d) => d.querySelector("summary")?.textContent === "Left out (1)",
    )!;
    const leftOut = [...leftOutBox.querySelectorAll("li")].map((li) => li.textContent);
    expect(leftOut).toEqual(["prd_goneToo heavy; Too dear"]);
    expect(document.getElementById("couldnt-check-title")?.textContent).toBe("Couldn't check (2)");
    const research = [...document.querySelectorAll<HTMLAnchorElement>("a")]
      .filter((l) => l.textContent?.startsWith("Research it"))
      .map((l) => l.getAttribute("href"));
    expect(research).toEqual([
      `https://www.google.com/search?q=${encodeURIComponent(c.name)}`,
      `https://www.google.com/search?q=${encodeURIComponent("prd_other Usb c ports")}`,
    ]);
  });

  it("the CSV and the printout follow the page after a change: its new order, then what it let back in", async () => {
    const result = buildMockResult(input, "success");
    const [a, b] = result.products as [ProductResult, ProductResult];
    const back: ProductResult = {
      id: "prd_back_in",
      name: "Back-in laptop",
      rank: null,
      score: null,
      criteria: [],
      offers: [],
    };
    result.rerank!.others.push(back);
    csv.products = null;
    render(result);
    await openPanel();
    report(
      outcome({
        shown: [
          { productId: b.id, score: 81, move: 1 },
          { productId: a.id, score: 60, move: -1 },
        ],
        letIn: [back.id],
      }),
    );
    act(() => buttonNamed("Download CSV")!.click());
    const written = await until(() => csv.products);
    expect(written.map((p) => p.name)).toEqual([b.name, a.name, back.name]);
    const printed = [...document.querySelectorAll("[data-print-product] > p:first-child")].map(
      (p) => p.textContent,
    );
    expect(printed).toEqual([`1. ${b.name}`, `2. ${a.name}`, back.name]);
  });

  it("every weight at 0: the usual scores stand, and a product with none says so", async () => {
    const result = buildMockResult(input, "success");
    const [a, b] = result.products as [ProductResult, ProductResult];
    delete b.score;
    render(result);
    await openPanel();
    report(
      outcome({
        allZero: true,
        shown: [
          { productId: a.id, score: 0, move: 0 },
          { productId: b.id, score: 0, move: 0 },
        ],
      }),
    );
    expect(announced()).toBe("Every weight is 0, so the usual weights are used.");
    const [first, second] = cards();
    expect(first!.textContent).toContain(`Score ${a.score}`);
    expect(second!.textContent).toContain("No score");
    expect(second!.textContent).not.toMatch(/Score \d/);
  });

  it("coming back to decide's own result from the panel says so", async () => {
    const result = buildMockResult(input, "success");
    const [a] = result.products;
    render(result);
    await openPanel();
    report(null); // the panel's first word: nothing differs
    expect(announced()).not.toBe("Back to your original priorities.");
    report(outcome({ shown: [{ productId: a!.id, score: 90, move: 0 }] }));
    expect(document.querySelector("[data-original-confidence]")).not.toBeNull();
    report(null);
    expect(announced()).toBe("Back to your original priorities.");
    expect(document.querySelector("[data-original-confidence]")).toBeNull();
  });

  it("a comparison keeps its picks a change still shows, and stays open with two", async () => {
    const result = buildMockResult(input, "success");
    const [a, b, c] = result.products as [ProductResult, ProductResult, ProductResult];
    render(result);
    for (const p of [a, b, c]) {
      act(() =>
        document.querySelector<HTMLInputElement>(`input[aria-label="Compare ${p.name}"]`)!.click(),
      );
    }
    act(() => buttonNamed("Compare (3)")!.click());
    await until(() => document.querySelector('[aria-label="Comparison table"]'));
    await openPanel();
    report(
      outcome({
        shown: [
          { productId: a.id, score: 90, move: 0 },
          { productId: b.id, score: 80, move: 0 },
        ],
      }),
    );
    expect(buttonNamed("Compare (2)")).toBeTruthy();
    const table = document.querySelector('[aria-label="Comparison table"]')!;
    expect([...table.querySelectorAll("thead th")].map((th) => th.textContent)).toEqual([
      "Criterion",
      a.name,
      b.name,
    ]);
  });
});

describe("the notices above the results", () => {
  it("a search that couldn't finish says so, offers to try again, and says nothing about prices or matches", () => {
    const onRetry = vi.fn();
    const host = render(buildMockResult(input, "llm-unavailable"), { onRetry });
    expect(host.textContent).toContain(LLM_UNAVAILABLE_TEXT);
    act(() => buttonNamed("Try again")!.click());
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(announced()).toBe("The search couldn't finish.");
    expect(host.textContent).not.toContain("Prices checked");
    expect(host.textContent).not.toContain("No option matched your brief this time.");
  });

  it("without a way to try again, says it plainly", () => {
    const host = render(buildMockResult(input, "llm-unavailable"));
    expect(host.textContent).toContain("This search couldn't finish, so it found nothing to rank.");
    expect(buttonNamed("Try again")).toBeUndefined();
  });

  it("a stop that came too late, and a partial result with no note of its own, are both said", () => {
    const result = { ...buildMockResult(input, "success"), partial: true, coverageNote: null };
    const host = render(result, { stopCameTooLate: true });
    expect(host.textContent).toContain(
      "Your search had nearly finished when you stopped it, so here are the results.",
    );
    expect(host.textContent).toContain("These results are partial.");
  });

  it("a must-have to loosen is named, with a way to change it while the session lasts", () => {
    const host = render(buildMockResult(input, "relaxation"));
    expect(host.textContent).toContain("Must-have: Your budget");
    const change = [...host.querySelectorAll("a")].find(
      (l) => l.textContent === "Change must-haves",
    );
    expect(change?.getAttribute("href")).toBe(`/s/${SID}/brief`);
  });

  it("a saved search, whose session has ended, has no way to change its must-haves", () => {
    const host = render(buildMockResult(input, "relaxation"), { sessionId: null });
    expect(host.textContent).toContain("Must-have: Your budget");
    expect([...host.querySelectorAll("a")].some((l) => l.textContent === "Change must-haves")).toBe(
      false,
    );
  });

  it("one product and nothing else: the best match and no other options", () => {
    const result = buildMockResult(input, "success");
    render({ ...result, products: [result.products[0]!], rerank: null });
    expect(sectionNamed("Best match")).not.toBeNull();
    expect(sectionNamed("Other options")).toBeNull();
    expect(cards()).toHaveLength(1);
  });
});
