/**
 * The results page's panels on their own: the brief's sections (US-30), "Change what matters" (US-23, every change
 * worked out in the browser) and the side-by-side comparison (US-23). Rendered with React itself, from hand-made
 * data with made-up products only. Nothing here may call the server.
 */
import { act, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { BriefSections } from "@/components/results/BriefSections";
import CompareView from "@/components/results/CompareView";
import RerankPanel from "@/components/results/RerankPanel";
import { ALL_ZERO_NOTE } from "@/lib/interview/rubricEdits";
import type { Outcome } from "@/lib/results/rerank";
import { weightRows } from "@/lib/results/rubric";
import type { ClaimView, ProductResult, RerankData } from "@/lib/results/types";

let root: Root | null = null;
let host: HTMLElement;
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

function render(element: ReactElement) {
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  act(() => root!.render(element));
  return host;
}

function rerender(element: ReactElement) {
  act(() => root!.render(element));
}

function field(label: string): HTMLInputElement {
  const l = [...document.querySelectorAll("label")].find((x) => x.textContent?.trim() === label);
  const found = l ? (document.getElementById(l.htmlFor) as HTMLInputElement | null) : null;
  if (!found) throw new Error(`no field labelled ${label}`);
  return found;
}

/** Types into a field, or moves a slider, the way a browser does, so React sees the change. */
function type(label: string, value: string) {
  const target = field(label);
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  act(() => {
    setter.call(target, value);
    target.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

const alertFor = (label: string) => {
  const id = field(label).getAttribute("aria-describedby");
  return id ? document.getElementById(id) : null;
};

describe("the brief's sections", () => {
  const brief = {
    product: "Laptop",
    usedFor: "coding",
    budget: { min: null, max: 70000 },
    region: "India",
    mustHaves: ["16 GB RAM"],
    exclusions: ["Zenith", "refurbished"],
    source: "model" as const,
  };

  it("lists the must-haves with the budget, what counts most with where each weight came from, and leave-outs", () => {
    const onChange = vi.fn();
    render(
      <BriefSections
        brief={brief}
        rows={weightRows([
          { criterionId: "battery", title: "Battery life", weight: 6, origin: "answer" },
          { criterionId: "weight", title: "Weight", weight: 2 },
        ])}
        onChange={onChange}
      />,
    );
    const sections = [...host.querySelectorAll("section")];
    expect(sections.map((s) => s.querySelector("h2")?.textContent)).toEqual([
      "Must have",
      "What counts most",
      "Leave out",
    ]);
    expect([...sections[0]!.querySelectorAll("li")].map((li) => li.textContent)).toEqual([
      "Budget: Up to ₹70,000",
      "16 GB RAM",
    ]);
    const [battery, weight] = [...sections[1]!.querySelectorAll(":scope ul > li")];
    expect(battery!.textContent).toContain("From your answer");
    expect(weight!.textContent).not.toContain("From your answer");
    act(() =>
      battery!
        .querySelector<HTMLButtonElement>('button[aria-label="Change Battery life"]')!
        .click(),
    );
    expect(onChange).toHaveBeenCalledWith("battery");
    expect([...sections[2]!.querySelectorAll("li")].map((li) => li.textContent)).toEqual([
      "Zenith",
      "refurbished",
    ]);
    expect(host.firstElementChild?.className).toBe("space-y-8");
  });

  it("compact, with nothing to change: no Change buttons, and the summary's smaller spacing", () => {
    render(
      <BriefSections
        brief={{ ...brief, budget: null, mustHaves: [], exclusions: [] }}
        rows={[]}
        compact
      />,
    );
    expect(host.firstElementChild?.className).toBe("space-y-6 text-sm");
    expect(host.textContent).toContain("No must-haves. Every option will be compared.");
    expect([...host.querySelectorAll("h2")].map((h) => h.textContent)).toEqual(["Must have"]);
    expect(host.querySelector("button")).toBeNull();
  });
});

describe("change what matters", () => {
  const data = (over: Partial<RerankData> = {}): RerankData => ({
    weights: [
      { criterionId: "cpu", title: "CPU speed", weight: 8 },
      { criterionId: "battery", title: "Battery life", weight: 2 },
    ],
    scored: [
      {
        productId: "prd_a",
        contributions: [
          { criterionKey: "cpu", score: 9, state: "verified" },
          { criterionKey: "battery", score: 3, state: "verified" },
        ],
      },
      {
        productId: "prd_b",
        contributions: [
          { criterionKey: "cpu", score: 4, state: "verified" },
          { criterionKey: "battery", score: 9, state: "verified" },
        ],
      },
    ],
    budget: { min: 20000, max: 80000, currency: "INR" },
    rules: [],
    checked: {},
    exclusions: [],
    tier: [],
    held: [],
    others: [],
    canRefilter: true,
    ...over,
  });

  const shares = () =>
    [...host.querySelectorAll("[data-rerank-weight] span.font-semibold")].map((s) => s.textContent);

  function panel(d: RerankData, resetKey = 0, onOutcome = vi.fn<(o: Outcome | null) => void>()) {
    return {
      onOutcome,
      element: <RerankPanel data={d} resetKey={resetKey} onOutcome={onOutcome} />,
    };
  }

  it("a slider moves its weight, number box and share at once, and reports the new result", () => {
    const { onOutcome, element } = panel(data());
    render(element);
    expect(onOutcome).toHaveBeenLastCalledWith(null); // nothing differs yet
    expect(shares()).toEqual(["80%", "20%"]);

    type("CPU speed, slide from 0 to 10", "2");
    expect(field("CPU speed, from 0 to 10").value).toBe("2");
    expect(shares()).toEqual(["50%", "50%"]);
    const last = onOutcome.mock.calls.at(-1)![0];
    expect(last?.changed).toBe(true);
  });

  it("a weight out of range says so; the slider clears it, and leaving the box puts back the weight in use", () => {
    render(panel(data()).element);
    type("CPU speed, from 0 to 10", "11");
    const box = field("CPU speed, from 0 to 10");
    expect(box.getAttribute("aria-invalid")).toBe("true");
    expect(alertFor("CPU speed, from 0 to 10")?.textContent).toBe("Enter a number from 0 to 10.");
    expect(shares()).toEqual(["80%", "20%"]); // the bad number changes nothing

    act(() => {
      box.dispatchEvent(new FocusEvent("focusout", { bubbles: true }));
    });
    expect(box.value).toBe("8");

    type("CPU speed, from 0 to 10", "");
    expect(alertFor("CPU speed, from 0 to 10")?.textContent).toBe("Enter a number from 0 to 10.");
    type("CPU speed, slide from 0 to 10", "5");
    expect(box.getAttribute("aria-invalid")).toBeNull();
    expect(alertFor("CPU speed, from 0 to 10")).toBeNull();
    expect(box.value).toBe("5");
  });

  it("every weight at zero says what that means", () => {
    render(panel(data()).element);
    type("CPU speed, from 0 to 10", "0");
    type("Battery life, from 0 to 10", "0");
    expect(host.querySelector("[data-rerank-note]")?.textContent).toBe(ALL_ZERO_NOTE);
  });

  it("the budget refuses what isn't an amount, and a top below the bottom, and takes rupees as typed", () => {
    const { onOutcome, element } = panel(data());
    render(element);
    expect(field("Budget up to (₹)").value).toBe("80000");
    expect(field("Budget from (₹)").value).toBe("20000");

    type("Budget up to (₹)", "lots");
    expect(alertFor("Budget up to (₹)")?.textContent).toBe(
      "Enter an amount in rupees, such as 70000.",
    );
    type("Budget up to (₹)", "0");
    expect(alertFor("Budget up to (₹)")?.textContent).toBe(
      "Enter an amount in rupees, such as 70000.",
    );
    type("Budget up to (₹)", "10000");
    expect(alertFor("Budget up to (₹)")?.textContent).toBe(
      "The lowest amount must be below the highest.",
    );
    expect(onOutcome).toHaveBeenLastCalledWith(null); // none of these was taken

    type("Budget up to (₹)", "₹90,000");
    expect(field("Budget up to (₹)").getAttribute("aria-invalid")).toBeNull();
    expect(alertFor("Budget up to (₹)")?.textContent).toBe("Now ₹90,000");
    expect(onOutcome.mock.calls.at(-1)![0]?.changed).toBe(true);

    type("Budget from (₹)", "95000");
    expect(alertFor("Budget from (₹)")?.textContent).toBe(
      "The lowest amount must be below the highest.",
    );
  });

  it("shows only the budget's own sides", () => {
    render(panel(data({ budget: { min: null, max: 80000, currency: "INR" } })).element);
    expect(field("Budget up to (₹)").value).toBe("80000");
    expect(() => field("Budget from (₹)")).toThrow();
  });

  it("with no budget, its must-haves still show and can be switched off", () => {
    const rule = {
      id: "rule_ram",
      attribute: "ram_gb",
      operator: ">=",
      value: 16,
      unit: "GB",
      sourceText: "at least 16 GB RAM",
      active: true,
    };
    const { onOutcome, element } = panel(data({ budget: null, rules: [rule] }));
    render(element);
    expect(() => field("Budget up to (₹)")).toThrow();
    const box = host.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
    expect(box.closest("label")?.textContent).toBe("Must have: at least 16 GB RAM");
    expect(box.checked).toBe(true);
    act(() => box.click());
    expect(box.checked).toBe(false);
    expect(onOutcome.mock.calls.at(-1)![0]?.changed).toBe(true);
  });

  it("with no budget and no must-haves, or an old result, there is nothing to re-filter", () => {
    render(panel(data({ budget: null })).element);
    expect([...host.querySelectorAll("legend")].map((l) => l.textContent)).toEqual([
      "How much each one matters",
    ]);
    rerender(panel(data({ canRefilter: false })).element);
    expect([...host.querySelectorAll("legend")].map((l) => l.textContent)).toEqual([
      "How much each one matters",
    ]);
  });

  it("a new result starts again from its own priorities, budget and must-haves", () => {
    const first = data({ budget: { min: null, max: 80000, currency: "INR" } });
    const { onOutcome, element } = panel(first);
    render(element);
    type("CPU speed, from 0 to 10", "3");

    const next = data({
      weights: [...first.weights, { criterionId: "keys", title: "Key comfort", weight: 5 }],
      budget: { min: 20000, max: 80000, currency: "INR" },
      rules: [
        {
          id: "rule_ssd",
          attribute: "ssd_gb",
          operator: ">=",
          value: 512,
          unit: "GB",
          sourceText: "an SSD of 512 GB",
          active: false,
        },
      ],
    });
    // What the panel draws on its way to the new result, before it starts again from it.
    const seen = new MutationObserver(() => undefined);
    seen.observe(host, { subtree: true, characterData: true, characterDataOldValue: true });
    rerender(<RerankPanel data={next} resetKey={0} onOutcome={onOutcome} />);
    const changes = seen.takeRecords().map((r) => r.oldValue);
    seen.disconnect();

    expect(changes).toContain("none"); // the new lower budget had no amount for a moment
    expect(field("CPU speed, from 0 to 10").value).toBe("8");
    expect(field("Key comfort, from 0 to 10").value).toBe("5");
    expect(field("Budget from (₹)").value).toBe("20000");
    expect(alertFor("Budget from (₹)")?.textContent).toBe("Now ₹20,000");
    expect(host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.checked).toBe(false);
    expect(onOutcome).toHaveBeenLastCalledWith(null);
  });

  it("going back to the original priorities starts again from them", () => {
    const d = data();
    const { onOutcome, element } = panel(d);
    render(element);
    type("CPU speed, from 0 to 10", "11");
    type("Battery life, from 0 to 10", "7");
    rerender(<RerankPanel data={d} resetKey={1} onOutcome={onOutcome} />);
    expect(field("CPU speed, from 0 to 10").value).toBe("8");
    expect(field("Battery life, from 0 to 10").value).toBe("2");
    expect(host.querySelector('[role="alert"]')).toBeNull();
    expect(onOutcome).toHaveBeenLastCalledWith(null);
  });

  it("with nothing to re-weight, shows no sliders", () => {
    render(panel(data({ scored: [], budget: null })).element);
    expect(host.querySelector("fieldset")).toBeNull();
    expect(host.querySelector("h2")?.textContent).toBe("Change what matters");
  });
});

describe("the comparison", () => {
  const claim = (id: string, side: ClaimView["side"]): ClaimView => ({
    claimId: id,
    side,
    quote: "about 10 hours",
    quoteWithheld: null,
    valueText: "10 hours",
    source: {
      id: `src_${id}`,
      name: "example-reviews.in",
      typeLabel: "Review",
      url: "https://example-reviews.in/nova",
      dateLabel: null,
    },
  });

  const product = (over: Partial<ProductResult>): ProductResult => ({
    id: "prd_nova",
    name: "Nova Book 14",
    rank: 1,
    dataCoverage: 72,
    criteria: [],
    offers: [],
    ...over,
  });

  const nova = product({
    criteria: [
      {
        criterionId: "battery",
        label: "Battery life",
        state: "verified",
        value: "10 hours",
        claims: [claim("c1", "supporting")],
      },
      { criterionId: "weight", label: "Weight", state: "estimated", value: null },
      { criterionId: "screen", label: "Screen", state: "unknown", value: null },
      {
        criterionId: "keys",
        label: "Key comfort",
        state: "disputed",
        value: null,
        sources: [
          { source: "maker", value: "great" },
          { source: "reddit", value: "mushy" },
        ],
      },
    ],
  });
  const orion = product({
    id: "prd_orion",
    name: "Orion Play 15",
    dataCoverage: null,
    criteria: [
      {
        criterionId: "battery",
        label: "Battery life",
        state: "verified",
        value: "6 hours",
        claims: [],
      },
      { criterionId: "weight", label: "Weight", state: "verified", value: "2.4 kg" },
    ],
  });

  const cell = (row: string, col: number) => {
    const tr = [...host.querySelectorAll("tbody tr")].find(
      (r) => r.querySelector("th")?.textContent === row,
    )!;
    return tr.querySelectorAll("td")[col]!;
  };

  it("shows each value with how sure we are, Not verified for a missing one, and focuses its heading", () => {
    const onClose = vi.fn();
    render(<CompareView products={[nova, orion]} onClose={onClose} />);
    const heading = host.querySelector("h2")!;
    expect(heading.textContent).toBe("Compare 2 products");
    expect(document.activeElement).toBe(heading);
    expect([...host.querySelectorAll("thead th")].map((th) => th.textContent)).toEqual([
      "Criterion",
      "Nova Book 14",
      "Orion Play 15",
    ]);
    expect(cell("Battery life", 0).textContent).toBe("10 hoursVerified");
    expect(cell("Weight", 0).textContent).toBe("No value givenEstimated. Data coverage 72%");
    expect(cell("Screen", 0).textContent).toBe("Not verified");
    expect(cell("Screen", 1).textContent).toBe("Not verified"); // Orion has no such criterion
    expect(cell("Key comfort", 0).textContent).toContain("Sources disagree");
    expect(cell("Key comfort", 0).textContent).toContain("reddit: mushy");
    expect(cell("Weight", 1).textContent).toBe("2.4 kgVerified");
    // Without a drawer to open, no Sources buttons.
    expect(host.querySelector("tbody button")).toBeNull();

    act(() =>
      [...host.querySelectorAll("button")]
        .find((b) => b.textContent === "Close comparison")!
        .click(),
    );
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("opens the sources for a value that has some, from the button pressed", () => {
    const onShowSources = vi.fn();
    render(
      <CompareView products={[nova, orion]} onClose={vi.fn()} onShowSources={onShowSources} />,
    );
    const buttons = [...host.querySelectorAll<HTMLButtonElement>("tbody button")];
    expect(buttons.map((b) => b.getAttribute("aria-label"))).toEqual([
      "Sources for Nova Book 14's Battery life",
    ]);
    act(() => buttons[0]!.click());
    expect(onShowSources).toHaveBeenCalledWith(nova, nova.criteria[0], buttons[0]);
  });

  it("with no products, has no rows", () => {
    render(<CompareView products={[]} onClose={vi.fn()} />);
    expect(host.querySelector("h2")?.textContent).toBe("Compare 0 products");
    expect(host.querySelectorAll("tbody tr")).toHaveLength(0);
  });
});
