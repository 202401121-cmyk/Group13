/**
 * The live ResearchService. It reads the finished interview's rubric from GET /api/presearch/{id}, starts a
 * run with POST /api/search/runs, follows its Server-Sent Events, and turns the run's SearchResult into the
 * screens' ResearchResult. This file is the only place that happens. A value the contract does not carry (a
 * product image, a value-for-money verdict) is left empty, never made up. Each value's claims come from the
 * result's citations and sources; "Where this comes from" asks the evidence route for more, and falls back to
 * those claims if it can't answer. Every answer is checked against its contract before anything else reads it.
 */
import {
  ApiError,
  MESSAGES,
  SEARCH_ID_PATTERN,
  SESSION_ID_PATTERN,
  TIMEOUTS,
  type ApiClient,
} from "@/lib/api/client";
import { checkContract, loadContracts } from "@/lib/api/schemas";
import { keyInWords } from "@/lib/text";
import type { EvidenceResponse } from "@/types/contracts/EvidenceResponse";
import type { ProgressEvent as WireEvent } from "@/types/contracts/ProgressEvent";
import type { SearchRequest } from "@/types/contracts/SearchRequest";
import type {
  Citation,
  Offer as WireOffer,
  ProductSummary,
  RankedProduct,
  ResolvedValue,
  SearchResult,
  Source,
  SourceType,
} from "@/types/contracts/SearchResult";
import type { SearchRun } from "@/types/contracts/SearchRun";
import type { SharedResult } from "@/types/contracts/SharedResult";
import {
  ResearchError,
  type CancelOutcome,
  type CheckedRead,
  type ClaimView,
  type CommunityRead,
  type CriterionValue,
  type EvidenceView,
  type ExcludedProduct,
  type FollowHandlers,
  type Offer,
  type ProductResult,
  type ProgressEvent,
  type PromotionalReason,
  type ReasonView,
  type RerankData,
  type ResearchInput,
  type ResearchResult,
  type ResearchService,
  type RubricItem,
  type RunSnapshot,
  type SourceRef,
  type SourcedPrice,
} from "./types";
import { formatINR } from "@/lib/request/format";
import { WITHHELD, isPriceStale, newestPriceTime, shortDay, sourceDateLabel } from "./view";

/** What a card reads of a source: a shared result's sources keep these and no more (US-37). */
type SourceFields = Pick<
  Source,
  "id" | "url" | "type" | "site" | "community" | "title" | "published_at" | "fetched_at"
>;

/** What a card reads of a ranked product: a shared result's ranking has these too (US-37). */
type RankedFields = Pick<
  RankedProduct,
  | "product_id"
  | "rank"
  | "score"
  | "contributions"
  | "coverage"
  | "chance_first"
  | "confidence"
  | "label"
  | "gap_to_leader"
  | "tied_with"
  | "separating_criterion"
  | "unchecked"
  | "unchecked_reasons"
>;

/** What a card reads of a store's offer. A shared one never says whether it is over the shopper's budget. */
type OfferFields = Pick<
  WireOffer,
  "product_id" | "store" | "url" | "price" | "availability" | "as_of"
> & { over_budget?: boolean };

export const FINISH_FIRST = "Finish the questions first, then start the research.";

const STATES: Record<ResolvedValue["state"], CriterionValue["state"]> = {
  known: "verified",
  disputed: "disputed",
  unknown: "unknown",
  estimated: "estimated",
};

function valueText(v: ResolvedValue | undefined): string | null {
  if (!v) return null;
  if (typeof v.value === "boolean") return v.value ? "Yes" : "No";
  if (v.value !== null) return String(v.value);
  if (v.score !== null) return `${v.score} / 10`;
  return null;
}

/** The kinds of source, in plain words. */
export const SOURCE_TYPES: Record<SourceType, string> = {
  review_site: "Review site",
  reddit: "Reddit",
  manufacturer: "Maker's site",
  lab: "Lab test",
  retailer: "Store",
  web_search: "Web search",
  youtube: "YouTube",
};

export { WITHHELD };

const withheldFor = (type: SourceType) => (type === "reddit" ? WITHHELD.reddit : WITHHELD.other);

function sourceRef(s: SourceFields): SourceRef {
  return {
    id: s.id,
    // The site, else the community ("r/..."), else the page's title.
    name: s.site || s.community || s.title || s.url,
    typeLabel: SOURCE_TYPES[s.type],
    url: s.url,
    dateLabel: sourceDateLabel(s.published_at, s.fetched_at),
  };
}

/** The two fields of the promotional label (US-36, 1.15.0), as a citation or the evidence route gives them. */
interface Promotion {
  promotional: boolean;
  promotional_reason: PromotionalReason | null;
}

/**
 * A claim's promotional label (US-36, 1.15.0), set only on a flagged claim. A result saved before 1.15.0 has neither
 * field, though the generated type says both are there: it reads as not flagged, as does a label with no reason.
 */
function promotionOf(c: Promotion): Pick<ClaimView, "promotional" | "promotionalReason"> {
  const { promotional, promotional_reason: reason } = c as Partial<Promotion>;
  return promotional === true && reason ? { promotional: true, promotionalReason: reason } : {};
}

/** The result's citations and sources, looked up by ID. */
interface Cited {
  citations: Map<string, Citation>;
  sources: Map<string, SourceFields>;
}

/**
 * A value's claims: supporting first, then conflicting. A claim with no citation or no source is left out,
 * never filled in. Estimated and unknown values rest on no source, so they have none.
 */
function claimsFor(v: ResolvedValue | undefined, cited: Cited): ClaimView[] {
  if (!v || v.state === "estimated" || v.state === "unknown") return [];
  return citedClaims(
    [
      ...v.supporting_claim_ids.map((id) => [id, "supporting"] as const),
      ...v.conflicting_claim_ids.map((id) => [id, "conflicting"] as const),
    ],
    cited,
  );
}

/** Claims by ID, each with its citation and source. An ID with neither is left out, never filled in. */
function citedClaims(sides: (readonly [string, ClaimView["side"]])[], cited: Cited): ClaimView[] {
  return sides.flatMap(([id, side]): ClaimView[] => {
    const citation = cited.citations.get(id);
    const source = citation && cited.sources.get(citation.source_id);
    if (!citation || !source) return [];
    return [
      {
        claimId: id,
        side,
        quote: citation.quote,
        quoteWithheld: citation.quote === null ? withheldFor(source.type) : null,
        source: sourceRef(source),
        ...promotionOf(citation),
      },
    ];
  });
}

/** decide's key for a product's price (backend/app/decide/rules.py PRICE_KEY). */
const PRICE_KEY = "price_inr";

/**
 * A price a source gave, for a product with no store offer (S4-30): its price_inr value, known or disputed, with
 * at least one supporting claim. A number is shown in rupees; text is shown as the source wrote it, never read
 * as a price here (decide does that). Anything else is no sourced price.
 */
function sourcedPrice(
  summary: Pick<ProductSummary, "values"> | undefined,
  cited: Cited,
): SourcedPrice | null {
  const v = summary?.values.find((x) => x.criterion_key === PRICE_KEY);
  if (!v || (v.state !== "known" && v.state !== "disputed")) return null;
  const text =
    typeof v.value === "number" && Number.isFinite(v.value) && v.value > 0
      ? `₹${formatINR(v.value)}`
      : typeof v.value === "string" && v.value.trim()
        ? v.value.trim()
        : null;
  const claims = claimsFor(v, cited);
  const first = claims.find((c) => c.side === "supporting");
  if (!text || !first) return null;
  const citation = cited.citations.get(first.claimId);
  const source = citation && cited.sources.get(citation.source_id);
  return {
    text,
    site: first.source.name,
    seen: shortDay(source?.fetched_at),
    state: STATES[v.state],
    claims,
  };
}

/** Points a criterion added to the 0-100 score: decide adds up contribution x 10. */
const pointsOf = (contribution: number) => Math.round(contribution * 100) / 10;

/** The three criteria that added the most points. An unknown value is never counted as 0 points. */
function reasonsFor(
  r: RankedFields,
  rows: CriterionValue[],
  label: (key: string) => string,
): ReasonView[] {
  return [...r.contributions]
    .sort((a, b) => {
      const unknown = Number(a.state === "unknown") - Number(b.state === "unknown");
      return unknown || b.contribution - a.contribution;
    })
    .slice(0, 3)
    .map((c) => ({
      criterionId: c.criterion_key,
      label: label(c.criterion_key),
      state: STATES[c.state],
      points: c.state === "unknown" ? null : pointsOf(c.contribution),
      claims: rows.find((row) => row.criterionId === c.criterion_key)?.claims ?? [],
      basis: c.basis,
    }));
}

/** Every product tied with another shows the best rank in its group ("=2"); ranks are never invented. */
function displayRanks(ranked: RankedFields[]): Map<string, number> {
  const rank = new Map(ranked.map((r) => [r.product_id, r.rank]));
  const shown = new Map<string, number>();
  for (const r of ranked) {
    const group = [r.product_id, ...r.tied_with]
      .map((id) => rank.get(id))
      .filter((n) => n !== undefined);
    shown.set(r.product_id, Math.min(...group));
  }
  return shown;
}

/** The search's own rubric decides which criteria a card lists, in its order. */
function criteriaRows(
  summary: Pick<ProductSummary, "values"> | undefined,
  keys: string[],
  label: (key: string) => string,
  cited: Cited,
): CriterionValue[] {
  return keys.map((key) => {
    const v = summary?.values.find((x) => x.criterion_key === key);
    const unit = unitOf(v, cited);
    // No value at all is "unknown", shown as "Not verified" — never as zero (build rule 6).
    return {
      criterionId: key,
      label: label(key),
      state: v ? STATES[v.state] : "unknown",
      value: valueText(v),
      ...(unit ? { unit } : {}),
      claims: claimsFor(v, cited),
    };
  });
}

/** A number's unit, from the first claim it rests on that gives one ("kg"). Text, a yes or no and a score have none. */
function unitOf(v: ResolvedValue | undefined, cited: Cited): string | null {
  if (typeof v?.value !== "number") return null;
  for (const id of v.supporting_claim_ids) {
    const unit = cited.citations.get(id)?.unit;
    if (unit) return unit;
  }
  return null;
}

/** What the product cards are made from: a search's result, or a shared one (US-37). */
interface CardParts {
  /** A shared result's products have no community notes (SharedProductSummary, D-53): no split shows on them. */
  products: (Pick<ProductSummary, "product" | "values"> &
    Partial<Pick<ProductSummary, "community">>)[];
  explanations: SearchResult["explanations"];
  offers: OfferFields[];
  noOffer: Record<string, string>;
  keys: string[];
  label: (key: string) => string;
  cited: Cited;
  now: number;
}

/** Makes a ranked product's card, and a held product's (US-23, P-47), from the same parts. */
function cardMaker({
  products,
  explanations,
  offers,
  noOffer,
  keys,
  label,
  cited,
  now,
}: CardParts) {
  const summaries = new Map(products.map((p) => [p.product.id, p]));

  const offersFor = (productId: string): Offer[] =>
    offers
      .filter((o) => o.product_id === productId)
      .map((o): Offer => ({
        store: o.store,
        price: o.price && o.price.currency === "INR" ? o.price.amount : null,
        checkedAt: o.as_of,
        stale: isPriceStale(o.as_of, now),
        url: o.url,
        availability: o.availability,
        ...(o.over_budget === undefined ? {} : { overBudget: o.over_budget }),
      }));
  const priceFor = (productId: string) =>
    offers.some((o) => o.product_id === productId)
      ? null
      : sourcedPrice(summaries.get(productId), cited);

  const ranked = (r: RankedFields, shownRank: Map<string, number>): ProductResult => {
    const summary = summaries.get(r.product_id);
    const rows = criteriaRows(summary, keys, label, cited);
    const explanation = explanations.find((e) => e.product_id === r.product_id);
    // Each sentence keeps the claims it cites. The trade-off has none, so it stands on its own line.
    const parts = explanation
      ? explanation.sentences
          .map((s) => ({
            text: s.text,
            claims: citedClaims(
              s.claim_ids.map((id) => [id, "supporting"] as const),
              cited,
            ),
            supported: s.supported,
          }))
          .filter((p) => p.text)
      : [];
    const text = parts.map((p) => p.text).join(" ");
    return {
      id: r.product_id,
      name: summary?.product.name ?? r.product_id,
      imageUrl: null,
      /* v8 ignore next -- unreachable: every ranked product has a display rank */
      rank: shownRank.get(r.product_id) ?? r.rank,
      separatingCriterion: r.separating_criterion ? label(r.separating_criterion) : null,
      // Null when decide had nothing to rank on (S3-10b): the card says "No score", never 0.
      score: r.score,
      confidence: r.confidence,
      chanceFirst: r.chance_first === null ? null : Math.round(r.chance_first * 100),
      coverage: {
        checked: rows.filter((c) => c.state === "verified" || c.state === "disputed").length,
        total: rows.length,
      },
      dataCoverage: Math.round(r.coverage * 100),
      explanation: text || null,
      explanationParts: parts,
      tradeOff: explanation?.trade_off ?? null,
      unverified: (explanation?.unverified ?? []).map(label),
      explanationMethod: explanation?.method ?? null,
      // With no score there are no points to break down: no 0-point bars for criteria nothing was known about.
      contributions:
        r.score === null
          ? []
          : r.contributions.map((c) => ({
              criterionId: c.criterion_key,
              label: label(c.criterion_key),
              points: pointsOf(c.contribution),
            })),
      // Unscored, every contribution is unknown (decide's _unranked): there are no reasons it ranks anywhere.
      reasons: r.score === null ? [] : reasonsFor(r, rows, label),
      label: r.label,
      // The unchecked tier (US-31, D-103): what decide couldn't check, in its own words. Empty for a checked product.
      unchecked: uncheckedOf(r),
      uncheckedReasons: uncheckedReasonsOf(r),
      gapToLeader: r.score === null ? null : r.gap_to_leader,
      community: communityOf(summary, label),
      criteria: rows,
      offers: offersFor(r.product_id),
      storeSearchUrl: noOffer[r.product_id] ?? null,
      sourcedPrice: priceFor(r.product_id),
      value: null,
    };
  };

  // A held product's card, for when a change lets it back in (US-23, P-47): its values and prices, never a score.
  const held = (productId: string): ProductResult => ({
    id: productId,
    name: summaries.get(productId)?.product.name ?? productId,
    imageUrl: null,
    rank: null,
    score: null,
    criteria: criteriaRows(summaries.get(productId), keys, label, cited),
    offers: offersFor(productId),
    storeSearchUrl: noOffer[productId] ?? null,
    sourcedPrice: priceFor(productId),
    value: null,
  });

  return { ranked, held, summaries };
}

export function resultFromSearch(
  result: SearchResult,
  rubric: RubricItem[],
  now: number = Date.now(),
): ResearchResult {
  const titles = new Map(rubric.map((r) => [r.criterionId, r.title]));
  const label = (key: string) => titles.get(key) ?? keyInWords(key);
  const ranked = [...(result.decision?.ranked ?? [])].sort((a, b) => a.rank - b.rank);
  const shownRank = displayRanks(ranked);
  const cards = cardMaker({
    products: result.products,
    explanations: result.explanations,
    offers: result.commerce?.offers ?? [],
    noOffer: result.commerce?.no_offer ?? {},
    keys: result.request.rubric.weights.map((w) => w.key),
    label,
    cited: {
      citations: new Map(result.citations.map((c) => [c.claim_id, c])),
      sources: new Map(result.sources.map((s) => [s.id, s])),
    },
    now,
  });
  const products: ProductResult[] = ranked.map((r) => cards.ranked(r, shownRank));

  const filtered = result.decision?.filtered ?? [];
  const excluded = (group: "filtered_out" | "cant_tell"): ExcludedProduct[] =>
    filtered
      .filter((f) => f.group === group)
      .map((f) => ({
        name: cards.summaries.get(f.product_id)?.product.name ?? f.product_id,
        reason: f.reasons.join("; "),
        // The criterion's name, not the shopper's own words for the rule: this goes in a search link.
        ...(group === "cant_tell" && f.rule_attribute
          ? { criterion: label(f.rule_attribute) }
          : {}),
      }));

  const hint = result.decision?.relaxation_hint ?? null;
  return {
    searchId: result.search_id,
    rerank: rerankOf(result, ranked, label, cards.held),
    products,
    leftOut: excluded("filtered_out"),
    couldntCheck: excluded("cant_tell"),
    coverageNote: result.coverage_note,
    partial: result.partial,
    relaxation: hint ? { hint, mustHave: relaxedRule(result) } : null,
    // Only shown offers with a price say when prices were checked (S4-30).
    pricesCheckedAt: newestPriceTime(products),
    saved: result.saved,
    cachedAt: result.cached ? result.cached_at : null,
    llmUnavailable: result.llm_unavailable,
    source: "live",
  };
}

/**
 * A shared result (US-37, D-110), read-only: the shown products with their values, scores and confidence, each value's
 * claims and sources, the store prices and the coverage note. It has no explanations, nothing held back and nothing
 * to re-rank from, and no search ID: "Where this comes from" shows the claims it carries. It was saved, so it never
 * says it wasn't.
 */
export function resultFromShared(shared: SharedResult, now: number = Date.now()): ResearchResult {
  const ranked = [...shared.ranked].sort((a, b) => a.rank - b.rank);
  const cards = cardMaker({
    products: shared.products,
    explanations: [],
    offers: shared.offers,
    noOffer: shared.no_offer,
    keys: shared.criteria,
    label: keyInWords,
    cited: {
      citations: new Map(shared.citations.map((c) => [c.claim_id, c])),
      sources: new Map(shared.sources.map((s) => [s.id, s])),
    },
    now,
  });
  const shownRank = displayRanks(ranked);
  const products = ranked.map((r) => cards.ranked(r, shownRank));
  return {
    searchId: null,
    rerank: null,
    products,
    leftOut: [],
    couldntCheck: [],
    coverageNote: shared.coverage_note,
    partial: shared.partial,
    relaxation: null,
    pricesCheckedAt: newestPriceTime(products),
    saved: true,
    cachedAt: null,
    llmUnavailable: false,
    source: "live",
  };
}

/**
 * What the browser re-ranks and re-filters from (US-23, P-42), all from this result: the rubric's weights, budget
 * and rules, each shown product's criterion scores, and what decide's filter read (checked_values, 1.10.0). Null when
 * nothing could be scored, as there is nothing to re-rank.
 */
function rerankOf(
  result: SearchResult,
  ranked: RankedFields[],
  label: (key: string) => string,
  card: (productId: string) => ProductResult,
): RerankData | null {
  const decision = result.decision;
  if (!decision) return null;
  // Something to re-rank, or (decide showed nothing) products held back that a budget or rule change may let in.
  const heldOnly =
    ranked.length === 0 && decision.filtered.length > 0 && decision.checked_values.length > 0;
  if (!ranked.some((r) => r.score !== null) && !heldOnly) return null;
  const rubric = result.request.rubric;
  const money = rubric.budget?.max ?? rubric.budget?.min ?? null;
  const checked: Record<string, CheckedRead[]> = {};
  for (const v of decision.checked_values)
    (checked[v.product_id] ??= []).push({
      attribute: v.attribute,
      state: v.state,
      values: v.values,
      unit: v.unit ?? null,
      anyVersion: v.any_version,
      fromNames: v.from_names,
    });
  return {
    weights: rubric.weights.map((w) => ({
      criterionId: w.key,
      title: label(w.key),
      weight: w.weight,
    })),
    scored: ranked
      .filter((r) => uncheckedOf(r).length === 0)
      .map((r) => ({ productId: r.product_id, contributions: contributionsOf(r) })),
    // Decide's unchecked tier (D-103), in its order, with what each couldn't check.
    tier: ranked
      .filter((r) => uncheckedOf(r).length > 0)
      .map((r) => ({
        productId: r.product_id,
        contributions: contributionsOf(r),
        reasons: uncheckedReasonsOf(r),
        attributes: uncheckedOf(r),
      })),
    budget: money
      ? {
          min: rubric.budget?.min?.amount ?? null,
          max: rubric.budget?.max?.amount ?? null,
          currency: money.currency,
        }
      : null,
    rules: rubric.hard_rules.map((r) => ({
      id: r.id,
      attribute: r.attribute,
      operator: r.operator,
      value: r.value,
      unit: r.unit ?? null,
      sourceText: r.source_text,
      active: r.active,
    })),
    checked,
    exclusions: rubric.exclusions.map((e) => ({ kind: e.kind, value: e.value })),
    held: decision.filtered.map((f) => ({
      productId: f.product_id,
      group: f.group,
      reasons: f.reasons,
    })),
    others: decision.filtered.map((f) => card(f.product_id)),
    // A result from before 1.10.0 says nothing of what its filter read: it can be re-ranked, never re-filtered.
    canRefilter:
      decision.checked_values.length > 0 || decision.ranked.length + decision.filtered.length === 0,
  };
}

/**
 * Whether communities agree about it (US-42, 1.13.0): its label, the backend's sentence, and each criterion they split
 * on with every community's side. A result from before 1.13.0 has no criteria, though the generated type says so: it
 * keeps its label and note. Null when no community was compared.
 */
function communityOf(
  summary: Partial<Pick<ProductSummary, "community">> | undefined,
  label: (key: string) => string,
): CommunityRead | null {
  const c = summary?.community;
  if (!c) return null;
  const criteria = (c as Partial<typeof c>).criteria ?? [];
  return {
    label: c.label,
    note: c.note ?? null,
    splits: criteria
      .filter((k) => k.label === "split")
      .map((k) => ({
        criterion: k.criterion_key ? label(k.criterion_key) : "General opinion",
        sides: k.views.map((v) => ({ community: v.community, stance: v.stance })),
      })),
  };
}

/**
 * What decide couldn't check (1.12.0). A saved result from before 1.12.0 has neither field, though the generated type
 * says both are there: it reads as checked, as it was decided then.
 */
function uncheckedOf(r: RankedFields): string[] {
  return (r as Partial<RankedFields>).unchecked ?? [];
}

function uncheckedReasonsOf(r: RankedFields): string[] {
  return (r as Partial<RankedFields>).unchecked_reasons ?? [];
}

function contributionsOf(r: RankedFields): RerankData["scored"][number]["contributions"] {
  return r.contributions.map((c) => ({
    criterionKey: c.criterion_key,
    score: c.score,
    state: c.state,
  }));
}

/** What the shopper said for the rule that filtered out the most products; "" when no rule matches. */
function relaxedRule(result: SearchResult): string {
  const counts = new Map<string, number>();
  /* v8 ignore start -- unreachable: this is reached only with a hint, which comes from the decision */
  for (const f of result.decision?.filtered ?? []) {
    /* v8 ignore stop */
    if (f.rule_attribute) counts.set(f.rule_attribute, (counts.get(f.rule_attribute) ?? 0) + 1);
  }
  const top = [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0];
  return result.request.rubric.hard_rules.find((r) => r.attribute === top)?.source_text ?? "";
}

function claimValueText(c: EvidenceResponse["claims"][number]): string | null {
  if (c.value !== null) return c.unit ? `${c.value} ${c.unit}` : String(c.value);
  if (c.score !== null) return `${c.score} / 10`;
  return null;
}

/** The evidence route's answer, ready to show: the winning claims support the value, the rest disagree. */
function evidenceView(ev: EvidenceResponse): EvidenceView {
  const winning = new Set(ev.winning_claim_ids);
  const claims = ev.claims.map((c): ClaimView => ({
    claimId: c.claim_id,
    side: winning.has(c.claim_id) ? "supporting" : "conflicting",
    quote: c.quote,
    quoteWithheld:
      c.quote === null ? (ev.quote_withheld_reason ?? withheldFor(c.source.type)) : null,
    valueText: claimValueText(c),
    source: {
      id: c.source.id,
      name: c.source.name,
      typeLabel: SOURCE_TYPES[c.source.type],
      url: c.source.url,
      dateLabel: sourceDateLabel(null, c.source.fetched_at),
    },
    ...promotionOf(c),
  }));
  return {
    state: STATES[ev.state],
    // Supporting first, then what disagrees, each in the route's own order.
    claims: [
      ...claims.filter((c) => c.side === "supporting"),
      ...claims.filter((c) => c.side === "conflicting"),
    ],
    withheldReason: ev.quote_withheld_reason,
    from: "route",
  };
}

/** The session, checked whole against the contract. A search needs its request and the finished rubric. */
async function finishedInterview(data: unknown) {
  const { request, interview_step: step } = await checkContract("PresearchSession", data);
  // The contract allows an empty request (a session with none yet); a search does not.
  if (!request) throw new ApiError("bad_response", MESSAGES.badResponse);
  if (step?.kind !== "finished" || !step.rubric) throw new ResearchError("unknown", FINISH_FIRST);
  return { request, rubric: step.rubric };
}

function asResearchError(e: unknown): unknown {
  if (!(e instanceof ApiError)) return e;
  if (e.kind === "network" || e.kind === "timeout") return new ResearchError("network", e.message);
  if (e.status === 503) return new ResearchError("busy", e.message);
  if (e.kind === "limited") return new ResearchError("limited", e.message, e.retryAfterS);
  if (e.kind === "server") return new ResearchError("server", e.message);
  return new ResearchError("unknown", e.message);
}

/** The same, for the routes of a run that already has an ID: there, a 404 means the run is gone. */
function asRunError(e: unknown): unknown {
  if (e instanceof ApiError && e.kind === "expired")
    return new ResearchError("notFound", e.message);
  return asResearchError(e);
}

const badResponse = () => new ApiError("bad_response", MESSAGES.badResponse);

function toEvent(wire: WireEvent): ProgressEvent {
  return {
    id: wire.event_id,
    stage: wire.stage,
    status: wire.status,
    message: wire.message,
    sources: wire.sources_found,
  };
}

/** A stream's event, checked whole. One for another search is as unreadable as broken JSON. */
async function eventFrom(data: unknown, searchId: string): Promise<ProgressEvent> {
  const wire = await checkContract("ProgressEvent", parsed(data));
  if (wire.search_id !== searchId) throw badResponse();
  return toEvent(wire);
}

function parsed(data: unknown): unknown {
  if (typeof data !== "string") throw badResponse();
  try {
    return JSON.parse(data) as unknown;
  } catch {
    throw badResponse();
  }
}

const STATUS: Record<SearchRun["status"], RunSnapshot["status"]> = {
  queued: "running",
  running: "running",
  done: "done",
  partial: "done",
  failed: "failed",
  cancelled: "cancelled",
};

/** A run state, checked whole, with its result if it has one. */
async function runFrom(
  data: unknown,
  searchId: string,
  input: ResearchInput,
): Promise<RunSnapshot> {
  const wire = await checkContract("SearchRun", data);
  const ids = [
    wire.search_id,
    ...wire.progress.map((e) => e.search_id),
    ...(wire.result ? [wire.result.search_id] : []),
  ];
  if (ids.some((id) => id !== searchId)) throw badResponse();
  const status = STATUS[wire.status];
  // The contract's own rule: a result exactly when the run is done or partial.
  if ((status === "done") !== (wire.result !== null)) throw badResponse();
  return {
    searchId,
    status,
    startedAt: wire.started_at ? Date.parse(wire.started_at) : Date.now(), // none yet while it is queued
    events: wire.progress.map(toEvent),
    result: wire.result ? resultFromSearch(wire.result, input.rubric) : null,
  };
}

/** The part of the browser's EventSource this adapter uses; tests pass a fake. */
export interface EventSourceLike {
  readonly readyState: number;
  addEventListener(type: string, listener: (e: { data?: unknown }) => void): void;
  close(): void;
}

export interface LiveResearchOptions {
  baseUrl: string;
  openStream: (url: string) => EventSourceLike;
  /** Waits `ms`, then calls `then`; gives back what calls the wait off. Tests pass a fake: no real time passes. */
  wait?: (ms: number, then: () => void) => () => void;
}

/** The waits before each try at opening a dropped stream again (US-53): 1, 2, 4, 8, then 15 seconds. */
export const RECONNECT_WAITS_MS = [1_000, 2_000, 4_000, 8_000, 15_000] as const;
/** The tries at that, in a row with nothing heard, before the screen says the connection is lost. */
export const RECONNECT_TRIES = 6;

const realWait = (ms: number, then: () => void) => {
  const timer = setTimeout(then, ms);
  return () => clearTimeout(timer);
};

const runPath = (searchId: string) => `/api/search/runs/${searchId}`;

/**
 * A saved search stands in for its long-gone run by this key (US-29): its evidence comes from its saved row, at
 * GET /api/me/searches/{id}/evidence, owner only. The account adapter gives a saved result this key as its search ID.
 */
const SAVED_KEY = "saved:";
export const savedSearchKey = (id: string) => `${SAVED_KEY}${id}`;

function checkedId(searchId: string) {
  if (!SEARCH_ID_PATTERN.test(searchId)) {
    throw new ResearchError("notFound", "We couldn't find that search.");
  }
}

export function createLiveResearchService(
  client: ApiClient,
  options: LiveResearchOptions,
): ResearchService {
  const readRun = async (searchId: string, input: ResearchInput) =>
    runFrom(
      await client.get(runPath(searchId), { timeoutMs: TIMEOUTS.step, ownedRun: true }),
      searchId,
      input,
    );

  function follow(searchId: string, input: ResearchInput, handlers: FollowHandlers) {
    const wait = options.wait ?? realWait;
    let closed = false;
    let stream: EventSourceLike | null = null;
    let callOffWait: (() => void) | null = null;
    // Checking an event is asynchronous, so they are checked one at a time, in the order they came.
    let queue: Promise<void> = Promise.resolve();
    // Every event handed on, by ID, so a replayed one never is twice; the newest is where a new stream resumes.
    const handedOn = new Set<number>();
    let lastId = 0;
    // Tries at opening the stream again since one last said anything, and whether the open one has.
    let tries = 0;
    let heard = false;

    function close() {
      closed = true;
      stream?.close();
      callOffWait?.();
    }

    function inOrder(work: () => Promise<void>) {
      queue = queue.then(work).catch((e: unknown) => {
        if (closed) return;
        close();
        handlers.onError(asRunError(e));
      });
    }

    function end(run: RunSnapshot) {
      if (closed) return;
      close();
      handlers.onEnd(run);
    }

    /** Hands an event on unless it already was. True when it was news. */
    function handOn(event: ProgressEvent): boolean {
      if (handedOn.has(event.id)) return false;
      handedOn.add(event.id);
      lastId = Math.max(lastId, event.id);
      handlers.onEvent(event);
      return true;
    }

    /** The final event has come: the run's state is the answer, and if that can't be had, the event is. */
    async function finalEvent(data: unknown) {
      const last = await runFrom(parsed(data), searchId, input);
      if (last.status === "running") throw badResponse();
      stream?.close();
      let run = last;
      try {
        const now = await readRun(searchId, input);
        if (now.status !== "running") run = now;
      } catch (e) {
        if (e instanceof ApiError && e.kind === "bad_response") throw e;
      }
      end(run);
    }

    /**
     * The stream dropped (US-53): a lost connection, a 502, a proxy that won't carry it, or a 204 once the run has
     * ended. A stream that said nothing gets the run read first: an ended run shows its result, a gone one says so,
     * and one still going hands on what was missed. Then it opens again from the last event, after waits of 1, 2,
     * 4, 8, then 15 seconds. News (a new event, on a stream or in a run read here) starts the count again; after 6
     * tries in a row with no news, the screen says the connection is lost and offers to try again. Until then, with
     * no word for 60 seconds, it says so and offers to reload the result.
     */
    async function dropped() {
      if (closed) return; // the final event came first: the run has ended
      // Over a rate limit (US-47) the run is fine: the next try waits at least as long as the backend asks.
      let limitedMs = 0;
      if (!heard) {
        let run: RunSnapshot | null = null;
        try {
          run = await readRun(searchId, input);
        } catch (e) {
          const passing =
            e instanceof ApiError &&
            (e.kind === "network" ||
              e.kind === "timeout" ||
              e.kind === "server" ||
              e.kind === "limited");
          if (!passing) throw e;
          if (e.retryAfterS !== null) limitedMs = e.retryAfterS * 1000;
        }
        // Closed while it read: nothing more is said, and the check below makes no wait.
        if (run && !closed) {
          let news = false;
          for (const event of run.events) if (handOn(event)) news = true;
          if (news) tries = 0;
          if (run.status !== "running") {
            end(run);
            return;
          }
        }
      }
      if (tries >= RECONNECT_TRIES) throw new ResearchError("network", MESSAGES.network);
      const ms = Math.max(
        RECONNECT_WAITS_MS[Math.min(tries, RECONNECT_WAITS_MS.length - 1)]!,
        limitedMs,
      );
      tries += 1;
      if (closed) return;
      callOffWait = wait(ms, () => {
        callOffWait = null;
        open();
      });
    }

    function open() {
      /* v8 ignore if -- unreachable: close() clears the only timer that reopens */
      if (closed) return;
      heard = false;
      // The ID goes in the address, as a new stream (EventSource or fetch) can't be given Last-Event-ID itself.
      const resume = lastId > 0 ? `?last_event_id=${lastId}` : "";
      const es = options.openStream(`${options.baseUrl}${runPath(searchId)}/events${resume}`);
      stream = es;
      es.addEventListener("progress", (m) =>
        inOrder(async () => {
          if (closed) return; // come after it closed: not even checked
          const event = await eventFrom(m.data, searchId);
          if (closed || !handOn(event)) return; // a repeat is no news
          heard = true;
          tries = 0;
        }),
      );
      es.addEventListener("run", (m) =>
        inOrder(async () => {
          if (!closed) await finalEvent(m.data);
        }),
      );
      es.addEventListener("error", () => {
        // A stream already left behind has nothing more to say.
        if (closed || es !== stream) return;
        // The browser's own retry (every 3 s or so, for ever) gives way to the waits above.
        es.close();
        stream = null;
        inOrder(dropped);
      });
    }

    loadContracts("ProgressEvent", "SearchRun");
    open();
    return close;
  }

  return {
    isMock: false,
    async start(input) {
      if (!SESSION_ID_PATTERN.test(input.sessionId))
        throw new ResearchError("unknown", MESSAGES.expired);
      try {
        const session = await client.get(`/api/presearch/${input.sessionId}`, {
          timeoutMs: TIMEOUTS.step,
        });
        const { request, rubric } = await finishedInterview(session);
        const body: SearchRequest = {
          session_id: input.sessionId,
          user_id: null,
          raw_query: request,
          rubric,
        };
        const raw = await client.post("/api/search/runs", body, { timeoutMs: TIMEOUTS.step });
        return (await checkContract("SearchRunStarted", raw)).search_id;
      } catch (e) {
        throw asResearchError(e);
      }
    },
    async read(searchId, input) {
      checkedId(searchId);
      try {
        return await readRun(searchId, input);
      } catch (e) {
        throw asRunError(e);
      }
    },
    follow,
    async evidence(searchId, productId, criterionId, fallback): Promise<EvidenceView> {
      const fromCitations: EvidenceView = {
        state: null,
        claims: fallback,
        withheldReason: null,
        from: "citations",
      };
      if (!searchId) return fromCitations;
      const query = `product_id=${encodeURIComponent(productId)}&criterion_key=${encodeURIComponent(criterionId)}`;
      const saved = searchId.startsWith(SAVED_KEY) ? searchId.slice(SAVED_KEY.length) : null;
      const path = saved
        ? `/api/me/searches/${encodeURIComponent(saved)}/evidence?${query}`
        : `${runPath(encodeURIComponent(searchId))}/evidence?${query}`;
      try {
        // A run's 404 may be a stale token for an owned run; a saved row's 404 never is (a bad token is a 401).
        const raw = await client.get(path, { timeoutMs: TIMEOUTS.step, ownedRun: saved === null });
        const ev = await checkContract("EvidenceResponse", raw);
        const same =
          (saved !== null || ev.search_id === searchId) && // a saved answer names its run's search ID
          ev.product_id === productId &&
          ev.criterion_key === criterionId;
        return same ? evidenceView(ev) : fromCitations;
      } catch {
        // Not there (an older backend, or a run that is gone), unreadable or unreachable: the result's own
        // citations still say where each value came from. This never fails the results page.
        return fromCitations;
      }
    },
    async cancel(searchId): Promise<CancelOutcome> {
      checkedId(searchId);
      try {
        const { status, data } = await client.delete(runPath(searchId), {
          timeoutMs: TIMEOUTS.step,
          ownedRun: true,
        });
        const run = await checkContract("SearchRun", data);
        if (run.search_id !== searchId) throw badResponse();
        if (status === 202) return "stopping";
        return run.status === "cancelled" ? "stopped" : "tooLate";
      } catch (e) {
        throw asRunError(e);
      }
    },
  };
}
