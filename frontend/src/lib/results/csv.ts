/**
 * "Download CSV" (US-37, D-110): the results as a spreadsheet, built in the browser from the result already on the
 * page, in the order and with the products the page shows now (after a change of what matters, too). One row per
 * product per criterion: its value and unit, whether it was verified or estimated, the address
 * of each source it rests on, and whether a claim behind it may be promotional and why (US-36). Nothing is sent
 * anywhere.
 *
 * Every cell is quoted. A cell that a spreadsheet would read as a formula (one starting with =, +, -, @, a tab or a
 * carriage return, after any spaces) gets a ' in front first, so opening the file never runs anything a web page
 * wrote (OWASP's CSV injection advice). Loaded only when the button is pressed, so no page carries it on first load.
 */
import { PROMOTIONAL_LABEL, promotionalWords } from "./promotional";
import type { CriterionValue, ProductResult, ValueState } from "./types";

export const CSV_COLUMNS = [
  "Rank",
  "Product",
  "Score",
  "Confidence",
  "Criterion",
  "Value",
  "Unit",
  "Verified or estimated",
  "Source address",
  PROMOTIONAL_LABEL,
] as const;

/** U+FEFF, first in the file, so a spreadsheet reads it as UTF-8. */
const BYTE_ORDER_MARK = String.fromCharCode(0xfeff);

const STATE_WORDS: Record<ValueState, string> = {
  verified: "Verified",
  disputed: "Disputed",
  estimated: "Estimated",
  unknown: "Not verified",
};

/** What a spreadsheet would run as a formula: =, +, - or @ first (after spaces), or a tab or carriage return. */
const FORMULA = /^(?:\s*[=+\-@]|[\t\r])/;

/** One cell, safe to open: quoted, its quotes doubled, and a formula turned into plain text with a leading '. */
export function csvCell(value: string | number | null | undefined): string {
  const text = value == null ? "" : String(value);
  const safe = FORMULA.test(text) ? `'${text}` : text;
  return `"${safe.replace(/"/g, '""')}"`;
}

function sourcesOf(c: CriterionValue): string {
  const urls = (c.claims ?? []).map((claim) => claim.source.url);
  return [...new Set(urls)].join("; ");
}

/** "Yes: contains links" when a claim behind the value may be promotional (each reason once), else empty. */
function promotionalOf(c: CriterionValue): string {
  const words = (c.claims ?? []).flatMap((claim) => promotionalWords(claim) ?? []);
  return words.length > 0 ? `Yes: ${[...new Set(words)].join("; ")}` : "";
}

function productCells(p: ProductResult): (string | number | null)[] {
  return [p.rank, p.name, p.score ?? null, p.confidence ?? null];
}

/** The whole file: a header row, then one row per product per criterion, lines ended as RFC 4180 says. */
export function resultCsv(products: ProductResult[]): string {
  const rows: (string | number | null | undefined)[][] = [[...CSV_COLUMNS]];
  for (const p of products) {
    // A product with no criteria still gets its row, so it is never left out of the file.
    if (p.criteria.length === 0)
      rows.push([...productCells(p), null, null, null, null, null, null]);
    for (const c of p.criteria) {
      rows.push([
        ...productCells(p),
        c.label,
        // Unknown is not a value: the cell stays empty, never 0 (build rule 6).
        c.state === "unknown" ? null : c.value,
        c.unit,
        STATE_WORDS[c.state],
        sourcesOf(c),
        promotionalOf(c),
      ]);
    }
  }
  return `${rows.map((row) => row.map(csvCell).join(",")).join("\r\n")}\r\n`;
}

/** "shopsense-laptop-results-2026-12-01.csv": the kind of product and the day, never anything the shopper typed. */
export function csvFileName(category: string | null, now: Date = new Date()): string {
  const kind = (category ?? "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
  return `shopsense-${kind ? `${kind}-` : ""}results-${now.toISOString().slice(0, 10)}.csv`;
}

/** Saves the file through a link the browser downloads, then lets the address go. */
export function downloadCsv(
  products: ProductResult[],
  category: string | null,
  doc: Document = document,
) {
  // A byte-order mark first, so a spreadsheet reads the rupee sign as UTF-8.
  const blob = new Blob([BYTE_ORDER_MARK, resultCsv(products)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = doc.createElement("a");
  link.href = url;
  link.download = csvFileName(category);
  doc.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
