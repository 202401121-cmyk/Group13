/**
 * US-37 "Save as PDF" and "Download CSV". Save as PDF opens the browser's print dialog, and the print stylesheet keeps
 * the results (products, scores, confidence, the coverage note) and an evidence list with each quote and its source,
 * leaving out the site around them. Download CSV builds its file in the browser, from code fetched only when pressed.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ExportBar } from "@/components/results/ExportBar";
import { PrintEvidence } from "@/components/results/PrintEvidence";
import { ResultsView } from "@/components/results/ResultsView";
import { resultFromShared } from "@/lib/results/liveAdapter";
import type { ProductResult, ResearchResult } from "@/lib/results/types";
import type { SharedResult } from "@/types/contracts/SharedResult";
import sharedExample from "@/test/fixtures/shared_result.json";
import { button, byRole, mount, press, unmount } from "@/test/helpers/routeHarness";

vi.mock("@tanstack/react-router", () => ({
  Link: ({ to, children, className }: { to: string; children: ReactNode; className?: string }) => (
    <a href={to} className={className}>
      {children}
    </a>
  ),
}));

const css = readFileSync(resolve(__dirname, "../styles.css"), "utf8");

/** The stylesheet's @media print block, braces balanced. */
function printBlock(): string {
  const start = css.indexOf("@media print {");
  expect(start).toBeGreaterThan(0);
  let depth = 0;
  for (let i = css.indexOf("{", start); i < css.length; i++) {
    if (css[i] === "{") depth++;
    if (css[i] === "}" && --depth === 0) return css.slice(start, i + 1);
  }
  throw new Error("unbalanced @media print block");
}

const shared = resultFromShared(sharedExample as unknown as SharedResult, Date.UTC(2026, 11, 1));

const product = (over: Partial<ProductResult> = {}): ProductResult => ({
  id: "prd_a",
  name: "Sample laptop A",
  rank: 1,
  score: 81.5,
  confidence: "medium",
  dataCoverage: 86,
  criteria: [
    {
      criterionId: "weight",
      label: "Weight",
      state: "verified",
      value: "1.4",
      unit: "kg",
      claims: [
        {
          claimId: "clm_1",
          side: "supporting",
          quote: "It weighs 1.4 kg.",
          quoteWithheld: null,
          source: {
            id: "src_1",
            name: "reviews.example.com",
            typeLabel: "Review site",
            url: "https://reviews.example.com/a",
            dateLabel: "Checked 3 Nov 2026",
          },
        },
        {
          claimId: "clm_2",
          side: "conflicting",
          quote: null,
          quoteWithheld: "Reddit's words aren't kept.",
          source: {
            id: "src_2",
            name: "r/SuggestALaptop",
            typeLabel: "Reddit",
            url: "https://www.reddit.com/r/SuggestALaptop/comments/abc",
            dateLabel: null,
          },
        },
      ],
    },
    { criterionId: "battery_life", label: "Battery life", state: "estimated", value: "7 / 10" },
    { criterionId: "keyboard", label: "Keyboard", state: "unknown", value: null },
    { criterionId: "display", label: "Display", state: "disputed", value: "8" },
    { criterionId: "build", label: "Build", state: "verified", value: null },
  ],
  offers: [],
  ...over,
});

afterEach(() => {
  unmount();
  vi.restoreAllMocks();
});

describe("the print stylesheet", () => {
  it("is as agreed", () => {
    expect(printBlock()).toMatchSnapshot();
  });

  it("leaves out the site around the results, and prints black on white in either theme", () => {
    const block = printBlock();
    for (const hidden of ["header", "footer", '[data-print="hide"]', '[role="dialog"]'])
      expect(block).toContain(hidden);
    expect(block).toMatch(
      /header,\s+footer,\s+\[data-print="hide"\],[^{]*\{\s*display: none !important;/,
    );
    expect(block).toMatch(/body \*\s*\{[^}]*color: #000 !important;/);
    expect(block).toMatch(/html,\s+body\s*\{[^}]*background: #fff !important;/);
  });
});

describe("the printout's evidence", () => {
  const show = (products: ProductResult[]) => {
    const host = document.createElement("div");
    host.innerHTML = renderToStaticMarkup(<PrintEvidence products={products} />);
    return host;
  };

  it("lists each product's score, confidence and every quote with its source", () => {
    const host = show([product()]);
    const block = host.querySelector("[data-print-evidence]")!;
    expect(block.className).toContain("hidden print:block"); // never on screen
    const text = block.textContent!.replace(/\s+/g, " ");
    expect(text).toContain("Evidence and sources");
    expect(text).toContain("1. Sample laptop A");
    expect(text).toContain("Score 81.5 out of 100. Confidence: Medium. Data coverage: 86%.");
    expect(text).toContain("Weight: 1.4 kg (verified)");
    // A quote is a <q>, so the page prints it in quotation marks.
    expect(block.querySelector("q")?.textContent).toBe("It weighs 1.4 kg.");
    expect(text).toContain(
      "It weighs 1.4 kg. — reviews.example.com (Review site, Checked 3 Nov 2026), https://reviews.example.com/a",
    );
    expect(text).toContain(
      "Reddit's words aren't kept. — r/SuggestALaptop (Reddit), https://www.reddit.com/r/SuggestALaptop/comments/abc",
    );
    expect(text).toContain("Battery life: 7 / 10 (estimated)");
    expect(text).toContain("Keyboard: Not verified");
    expect(text).toContain("Display: 8 (sources disagree)");
    expect(text).toContain("Build: Not verified"); // no value is never shown as one
    expect(host.querySelectorAll("h2, h3, ul, li, article")).toHaveLength(0); // nothing counted twice
    expect(host.innerHTML).toMatchSnapshot();
  });

  it("says what couldn't be checked, and a product with no score or rank says so", () => {
    const text = show([
      product({
        rank: null,
        score: null,
        confidence: null,
        dataCoverage: null,
        uncheckedReasons: ["We couldn't find its price"],
        criteria: [],
      }),
    ]).textContent!;
    expect(text).toContain("Sample laptop A");
    expect(text).not.toContain("1. ");
    expect(text).toContain("No score.");
    expect(text).toContain("Not checked: We couldn't find its price.");
  });

  it("is left out when nothing was found", () => {
    expect(show([]).innerHTML).toBe("");
  });

  it("from a shared result keeps the evidence and sources it carries", () => {
    const text = show(shared.products).textContent!;
    expect(text).toContain("Nova Book 14");
    expect(text).toContain("https://");
  });
});

describe("the export buttons", () => {
  const result: ResearchResult = {
    products: [product()],
    leftOut: [],
    couldntCheck: [],
    saved: true,
    source: "live",
  };

  it("Save as PDF opens the browser's print dialog", async () => {
    const print = vi.fn();
    await mount(<ExportBar products={result.products} fileName="laptop" print={print} />);
    expect(document.querySelector("[data-print]")?.getAttribute("data-print")).toBe("hide");
    await press(button("Save as PDF"));
    expect(print).toHaveBeenCalledTimes(1);
  });

  it("Save as PDF calls window.print by default", async () => {
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    await mount(<ExportBar products={result.products} fileName="laptop" />);
    await press(button("Save as PDF"));
    expect(print).toHaveBeenCalledTimes(1);
  });

  it("Download CSV fetches the builder only when pressed, and downloads the file", async () => {
    const downloadCsv = vi.fn();
    const loadCsv = vi.fn(async () => ({ downloadCsv }));
    await mount(<ExportBar products={result.products} fileName="laptop" loadCsv={loadCsv} />);
    expect(loadCsv).not.toHaveBeenCalled();
    await press(button("Download CSV"));
    expect(downloadCsv).toHaveBeenCalledWith(result.products, "laptop");
    expect(byRole("status")).toEqual(["Your CSV file is downloading."]);
  });

  it("says so when the builder can't be fetched", async () => {
    await mount(
      <ExportBar
        products={result.products}
        fileName={null}
        loadCsv={() => Promise.reject(new Error("x"))}
      />,
    );
    await press(button("Download CSV"));
    expect(byRole("status")).toEqual([
      "We couldn't make the CSV file. Check your connection and try again.",
    ]);
  });

  it("downloads with the real builder by default", async () => {
    Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() });
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    await mount(<ExportBar products={result.products} fileName="laptop" />);
    await press(button("Download CSV"));
    expect(click).toHaveBeenCalledTimes(1);
  });
});

describe("on the results view", () => {
  it("a result with products has both buttons and the printout's evidence", async () => {
    await mount(<ResultsView result={shared} heading="Shared laptop results" sessionId={null} />);
    expect(button("Save as PDF")).toBeDefined();
    expect(button("Download CSV")).toBeDefined();
    expect(document.querySelector("[data-print-evidence]")).not.toBeNull();
    // A shared result has nothing to re-rank: no "Change what matters", no comparison.
    expect(button(/Change what matters/)).toBeUndefined();
  });

  it("a search that found nothing has neither", async () => {
    await mount(
      <ResultsView
        result={{ products: [], leftOut: [], couldntCheck: [], saved: true, source: "live" }}
        heading="Results"
        sessionId={null}
      />,
    );
    expect(button("Save as PDF")).toBeUndefined();
    expect(document.querySelector("[data-print-evidence]")).toBeNull();
  });
});
