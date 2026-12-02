/**
 * The evidence, for the printout only (US-37, D-110). On screen each value's quotes open in "Where this comes from";
 * a sheet of paper can't open anything, so the printout lists them here: for each product, its rank, score,
 * confidence and data coverage, then each criterion's value with every quote and the source it came from (name, kind,
 * date and address). Hidden on screen, where the cards and the drawer already show all of it, so it uses plain blocks:
 * no heading, list or article for a screen reader or a page's own outline to count twice.
 */
import { PROMOTIONAL_LABEL, promotionalWords } from "@/lib/results/promotional";
import type { ClaimView, ProductResult, ValueState } from "@/lib/results/types";

const STATE_WORDS: Record<ValueState, string> = {
  verified: "verified",
  disputed: "sources disagree",
  estimated: "estimated",
  unknown: "not verified",
};

const CONFIDENCE_WORDS = { high: "High", medium: "Medium", low: "Low" } as const;

function ClaimLine({ claim }: { claim: ClaimView }) {
  const s = claim.source;
  const promotional = promotionalWords(claim);
  return (
    <div data-print-claim className="mt-1">
      {claim.quote ? <q>{claim.quote}</q> : <span>{claim.quoteWithheld}</span>}{" "}
      {promotional && (
        <span data-print-promotional>
          ({PROMOTIONAL_LABEL}: {promotional}){" "}
        </span>
      )}
      <span>
        — {s.name} ({s.typeLabel}
        {s.dateLabel ? `, ${s.dateLabel}` : ""}), <span className="break-all">{s.url}</span>
      </span>
    </div>
  );
}

export function PrintEvidence({ products }: { products: ProductResult[] }) {
  if (products.length === 0) return null;
  return (
    <div data-print-evidence className="mt-10 hidden print:block">
      <p className="font-serif text-2xl">Evidence and sources</p>
      {products.map((p) => (
        <div key={p.id} data-print-product className="mt-6">
          <p className="text-lg font-semibold">
            {p.rank != null ? `${p.rank}. ` : ""}
            {p.name}
          </p>
          <p className="text-sm">
            {p.score != null ? `Score ${p.score} out of 100` : "No score"}
            {p.confidence ? `. Confidence: ${CONFIDENCE_WORDS[p.confidence]}` : ""}
            {p.dataCoverage != null ? `. Data coverage: ${p.dataCoverage}%` : ""}.
          </p>
          {(p.uncheckedReasons?.length ?? 0) > 0 && (
            <p className="text-sm">Not checked: {p.uncheckedReasons!.join(". ")}.</p>
          )}
          <div className="mt-2 text-sm">
            {p.criteria.map((c) => (
              <div key={c.criterionId} data-print-criterion className="mt-2">
                <span className="font-semibold">{c.label}:</span>{" "}
                {c.state === "unknown" || c.value === null
                  ? "Not verified"
                  : `${c.value}${c.unit ? ` ${c.unit}` : ""} (${STATE_WORDS[c.state]})`}
                {(c.claims?.length ?? 0) > 0 && (
                  <div className="ml-4">
                    {c.claims!.map((claim) => (
                      <ClaimLine key={`${claim.claimId}-${claim.side}`} claim={claim} />
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
