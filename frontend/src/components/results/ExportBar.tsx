/**
 * "Save as PDF" and "Download CSV" (US-37, D-110), for a finished result on screen.
 *
 * Save as PDF opens the browser's own print dialog, where the shopper picks "Save as PDF": the print stylesheet
 * (src/styles.css, "Printing") keeps the products, scores, confidence, each value's quotes with their sources and the
 * coverage note, and leaves out the site around them. No library is added. The CSV is built in the browser from the
 * result already loaded; its code is fetched only when the button is pressed, so no page carries it on first load.
 */
import { useState } from "react";
import { Download, Printer } from "lucide-react";
import { pillButton } from "@/components/shopsense/pill-button";
import type { ProductResult } from "@/lib/results/types";

const CSV_FAILED = "We couldn't make the CSV file. Check your connection and try again.";

export function ExportBar({
  products,
  fileName,
  print = () => window.print(),
  loadCsv = () => import("@/lib/results/csv"),
}: {
  /** The products as the page shows them now, in its order: the re-ranked ones after a change too. */
  products: ProductResult[];
  /** The kind of product, for the file's name ("laptop"); never anything the shopper typed. */
  fileName: string | null;
  /** For tests: what "Save as PDF" calls. */
  print?: () => void;
  /** For tests: where the CSV builder comes from. */
  loadCsv?: () => Promise<Pick<typeof import("@/lib/results/csv"), "downloadCsv">>;
}) {
  const [note, setNote] = useState("");
  const csv = () => {
    setNote("");
    loadCsv().then(
      (m) => {
        m.downloadCsv(products, fileName);
        setNote("Your CSV file is downloading.");
      },
      () => setNote(CSV_FAILED),
    );
  };
  return (
    <div data-print="hide" className="mt-6 flex flex-wrap items-center gap-3">
      <button
        type="button"
        onClick={print}
        className={`${pillButton({ variant: "outline", size: "sm" })} min-h-11`}
      >
        <Printer className="h-4 w-4" aria-hidden />
        Save as PDF
      </button>
      <button
        type="button"
        onClick={csv}
        className={`${pillButton({ variant: "outline", size: "sm" })} min-h-11`}
      >
        <Download className="h-4 w-4" aria-hidden />
        Download CSV
      </button>
      <p role="status" className="w-full text-sm text-muted-foreground empty:hidden">
        {note}
      </p>
    </div>
  );
}
