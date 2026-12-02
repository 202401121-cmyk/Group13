/**
 * US-37 "Download CSV": one row per product per criterion (value, unit, verified or estimated, source address, and
 * since US-36 whether a claim behind it may be promotional), built in the browser, and safe to open in a spreadsheet:
 * a cell that would run as a formula is turned into text.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { CSV_COLUMNS, csvCell, csvFileName, downloadCsv, resultCsv } from "./csv";
import type { ClaimView, ProductResult } from "./types";

const claim = (url: string, side: ClaimView["side"] = "supporting"): ClaimView => ({
  claimId: `clm_${url.length}`,
  side,
  quote: "About 1.4 kg on our scale.",
  quoteWithheld: null,
  source: { id: "src_1", name: "example.com", typeLabel: "Review site", url, dateLabel: null },
});

const product = (over: Partial<ProductResult> = {}): ProductResult => ({
  id: "prd_nova",
  name: "Nova Book 14",
  rank: 1,
  score: 78.3,
  confidence: "high",
  criteria: [
    {
      criterionId: "weight",
      label: "Weight",
      state: "verified",
      value: "1.4",
      unit: "kg",
      claims: [
        claim("https://reviews.example.com/nova"),
        claim("https://reviews.example.com/nova"), // the same page twice is listed once
        claim("https://maker.example.com/nova", "conflicting"),
      ],
    },
    { criterionId: "battery_life", label: "Battery life", state: "estimated", value: "7 / 10" },
    { criterionId: "keyboard", label: "Keyboard", state: "unknown", value: "0" },
    { criterionId: "display", label: "Display", state: "disputed", value: "8", claims: [] },
  ],
  offers: [],
  ...over,
});

/** The products as the page shows them. */
const result = (products: ProductResult[]) => products;

const lines = (csv: string) => csv.trimEnd().split("\r\n");

describe("the CSV file", () => {
  it("has a header, then one row per product per criterion", () => {
    const csv = resultCsv(
      result([product(), product({ id: "prd_b", name: "Kestrel", rank: 2, score: null })]),
    );
    const rows = lines(csv);
    expect(rows[0]).toBe(CSV_COLUMNS.map((c) => `"${c}"`).join(","));
    expect(rows).toHaveLength(1 + 2 * 4);
    expect(rows[1]).toBe(
      [
        "1",
        "Nova Book 14",
        "78.3",
        "high",
        "Weight",
        "1.4",
        "kg",
        "Verified",
        "https://reviews.example.com/nova; https://maker.example.com/nova",
        "",
      ]
        .map((c) => `"${c}"`)
        .join(","),
    );
    expect(rows[2]).toContain('"Battery life","7 / 10","","Estimated",""');
    // Unknown is never a value, so never 0: the cell stays empty.
    expect(rows[3]).toContain('"Keyboard","","","Not verified",""');
    expect(rows[4]).toContain('"Display","8","","Disputed",""');
    expect(rows[5]).toMatch(/^"2","Kestrel","","high",/); // no score: empty, never 0
    expect(csv.endsWith("\r\n")).toBe(true);
  });

  it("keeps a product with no criteria, on a row of its own", () => {
    const rows = lines(
      resultCsv(result([product({ criteria: [], rank: null, confidence: null })])),
    );
    expect(rows[1]).toBe('"","Nova Book 14","78.3","","","","","","",""');
  });

  it('says "May be promotional" and why, after the source address, when a claim behind a value is flagged', () => {
    const flagged = (
      url: string,
      promotionalReason: NonNullable<ClaimView["promotionalReason"]>,
    ): ClaimView => ({ ...claim(url), promotional: true, promotionalReason });
    const rows = lines(
      resultCsv(
        result([
          product({
            criteria: [
              {
                criterionId: "weight",
                label: "Weight",
                state: "verified",
                value: "1.4",
                // A flagged comment beside an honest review: the review still counts, and the label names the comment.
                claims: [
                  claim("https://reviews.example.com/nova"),
                  flagged("https://www.reddit.com/r/x/1", "links"),
                  flagged("https://www.reddit.com/r/x/2", "links"), // each reason once
                  flagged("https://www.reddit.com/r/x/3", "repeated_text"),
                ],
              },
              {
                criterionId: "battery_life",
                label: "Battery life",
                state: "verified",
                value: "8",
                claims: [claim("https://reviews.example.com/nova")],
              },
            ],
          }),
        ]),
      ),
    );
    expect(CSV_COLUMNS.slice(-2)).toEqual(["Source address", "May be promotional"]);
    expect(rows[1]!.endsWith('"Yes: contains links; repeated in several comments"')).toBe(true);
    expect(rows[2]!.endsWith('"https://reviews.example.com/nova",""')).toBe(true); // honest: empty
  });

  it("is only the header when nothing was found", () => {
    expect(lines(resultCsv(result([])))).toEqual([CSV_COLUMNS.map((c) => `"${c}"`).join(",")]);
  });
});

describe("a cell", () => {
  it.each([
    ['=HYPERLINK("http://evil.example","x")', `"'=HYPERLINK(""http://evil.example"",""x"")"`],
    ["+1+2", `"'+1+2"`],
    ["-2+3", `"'-2+3"`],
    ["@SUM(A1:A2)", `"'@SUM(A1:A2)"`],
    ["\t=1", `"'\t=1"`],
    ["\r=1", `"'\r=1"`],
    ["  =1", `"'  =1"`],
  ])("that a spreadsheet would run (%j) is kept as text", (text, cell) => {
    expect(csvCell(text)).toBe(cell);
  });

  it.each([
    ["Nova Book 14", `"Nova Book 14"`],
    ['A "quoted" name, with a comma', `"A ""quoted"" name, with a comma"`],
    ["a=b", `"a=b"`],
    [78.3, `"78.3"`],
    [null, `""`],
    [undefined, `""`],
  ])("that is plain (%j) is only quoted", (value, cell) => {
    expect(csvCell(value)).toBe(cell);
  });

  it("from a product's own name is made safe too", () => {
    const rows = lines(resultCsv(result([product({ name: "=cmd|' /C calc'!A0" })])));
    expect(rows[1]).toContain(`"'=cmd|' /C calc'!A0"`);
    expect(rows.slice(1).every((r) => !r.includes(',"=') && !r.startsWith('"='))).toBe(true);
  });
});

describe("the file's name and download", () => {
  afterEach(() => vi.restoreAllMocks());

  it("names the kind of product and the day, and nothing the shopper typed", () => {
    const day = new Date("2026-12-01T10:00:00Z");
    expect(csvFileName("laptop", day)).toBe("shopsense-laptop-results-2026-12-01.csv");
    expect(csvFileName("Air fryer!", day)).toBe("shopsense-air-fryer-results-2026-12-01.csv");
    expect(csvFileName(null, day)).toBe("shopsense-results-2026-12-01.csv");
    expect(csvFileName("--", day)).toBe("shopsense-results-2026-12-01.csv");
    expect(csvFileName("laptop")).toMatch(/^shopsense-laptop-results-\d{4}-\d{2}-\d{2}\.csv$/);
  });

  it("downloads the file through a link, with a byte-order mark, and lets the address go", async () => {
    const blobs: Blob[] = [];
    const make = vi.fn((b: Blob) => {
      blobs.push(b);
      return "blob:shopsense/1";
    });
    const revoke = vi.fn();
    Object.assign(URL, { createObjectURL: make, revokeObjectURL: revoke });
    const clicked: HTMLAnchorElement[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicked.push(this);
    });
    downloadCsv(result([product()]), "laptop");
    expect(clicked).toHaveLength(1);
    expect(clicked[0]!.download).toMatch(/^shopsense-laptop-results-/);
    expect(clicked[0]!.getAttribute("href")).toBe("blob:shopsense/1");
    expect(document.body.contains(clicked[0]!)).toBe(false); // taken away again
    expect(revoke).toHaveBeenCalledWith("blob:shopsense/1");
    expect(blobs[0]!.type).toBe("text/csv;charset=utf-8");
    const bytes = await new Promise<Uint8Array>((resolve) => {
      const reader = new FileReader(); // jsdom's Blob has no arrayBuffer()
      reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer));
      reader.readAsArrayBuffer(blobs[0]!);
    });
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    expect(new TextDecoder().decode(bytes)).toContain('"Nova Book 14"');
  });
});
