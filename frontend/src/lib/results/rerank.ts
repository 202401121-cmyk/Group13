/**
 * The shopper's changes to a finished result, worked out in the browser from what it already holds (US-23, P-42,
 * P-47): new weights re-rank the shown products with decide's own score (score.ts), and a new budget or rule re-filters
 * every decided product from what decide's filter read (refilter.ts). Never a server call.
 *
 * - The products decide showed keep decide's scores for each criterion; only the weights change (DECIDED 1). Nothing
 *   is compared again: a product's compared and estimated scores are the ones decide gave.
 * - With the weights as decide had them, decide's own order stands (it ranks by chance of being first, which needs its
 *   simulations): a budget or rule change only takes products out or lets them in. With new weights, the order is the
 *   new score's, and a tie in score keeps decide's order.
 * - Each move is counted from decide's own order.
 * - A product a re-filter lets back in has no scores for these priorities (decide scored only the shown ones). It
 *   joins the end of the list with no rank number, as "Not scored for these priorities" (P-47).
 * - With every weight at 0 the order is not re-worked: the note says the usual weights are used (US-09).
 * - Back at the original weights and rules, nothing has changed: decide's own result stands, chance of being first
 *   and confidence included.
 * - The unchecked tier (US-31, D-103): a product decide scored and the filter can't check (no failed rule, at least
 *   one unknown) is ranked in a tier of its own, scored on its own and always below every checked product. A change
 *   moves products between the two as decide would: a tier product whose unknown rule is switched off is checked, a
 *   checked product a new rule can't check joins the tier. A product decide never scored stays "can't tell".
 */
import { checksFor, grouped, refilter, relaxationHint, type Budget } from "./refilter";
import { rescore } from "./score";
import type { RerankData } from "./types";

export interface Choices {
  /** Each criterion's slider, 0 to 10. */
  weights: Record<string, number>;
  budget: Budget | null;
  /** Each rule on or off, by its id. */
  rulesOn: Record<string, boolean>;
}

export interface ShownRow {
  productId: string;
  /** The score on these weights; null when nothing could be scored. */
  score: number | null;
  /** Places up since decide's order: positive up, negative down, 0 the same. */
  move: number;
}

export interface TierRow extends ShownRow {
  /** Why it isn't checked, in decide's own words for "can't tell". */
  reasons: string[];
  /** The first rule's attribute it couldn't check, such as "price_inr"; null when the reason names none. */
  attribute: string | null;
}

export interface Outcome {
  /** False: the original weights and rules, so decide's own result stands. */
  changed: boolean;
  /** Every weight is 0: the usual weights are used and the order is decide's. */
  allZero: boolean;
  /** The checked products, best first. */
  shown: ShownRow[];
  /**
   * The unchecked tier (D-103): products decide scored that the filter now can't check, held by nothing it knows
   * fails. Scored on their own, best first, always below `shown`; never the best match. Each with what it can't check.
   */
  tier: TierRow[];
  /** Products a change let back in: no scores for these priorities (P-47). */
  letIn: string[];
  filteredOut: { productId: string; reasons: string[] }[];
  cantTell: { productId: string; reasons: string[]; attribute: string | null }[];
  /** With nothing shown: the change that lets the most products through. */
  hint: string | null;
}

export function originalChoices(data: RerankData): Choices {
  return {
    weights: Object.fromEntries(data.weights.map((w) => [w.criterionId, w.weight])),
    budget: data.budget,
    rulesOn: Object.fromEntries(data.rules.map((r) => [r.id, r.active])),
  };
}

function sameBudget(a: Budget | null, b: Budget | null): boolean {
  return (
    a === b ||
    (a !== null && b !== null && a.min === b.min && a.max === b.max && a.currency === b.currency)
  );
}

export function isOriginal(data: RerankData, choices: Choices): boolean {
  const first = originalChoices(data);
  return (
    data.weights.every((w) => choices.weights[w.criterionId] === first.weights[w.criterionId]) &&
    sameBudget(choices.budget, first.budget) &&
    data.rules.every((r) => choices.rulesOn[r.id] === first.rulesOn[r.id])
  );
}

type Scored = RerankData["scored"][number];

/**
 * One pool's order: decide's own when the weights are its and the pool is the one it ranked (it ranks by chance of
 * being first, which needs its simulations); with every weight at 0, decide's order with no new score; else the new
 * score's, a tie keeping decide's order.
 */
function ordered(
  pool: Scored[],
  weights: { key: string; weight: number }[],
  allZero: boolean,
  keepOrder: boolean,
  at: (id: string) => number,
): { productId: string; score: number | null }[] {
  if (allZero) return pool.map((s) => ({ productId: s.productId, score: null }));
  const rescored = rescore(pool, weights);
  const scoreOf = new Map(rescored.map((r) => [r.productId, r.score]));
  if (keepOrder)
    return pool.map((s) => ({ productId: s.productId, score: scoreOf.get(s.productId) ?? null }));
  return [...rescored].sort(
    (a, b) => (b.score ?? -Infinity) - (a.score ?? -Infinity) || at(a.productId) - at(b.productId),
  );
}

export function outcome(data: RerankData, choices: Choices): Outcome {
  if (!data.canRefilter)
    choices = { ...choices, budget: data.budget, rulesOn: originalChoices(data).rulesOn };
  // Decide's order: the checked products, then its unchecked tier (D-103).
  const decidedOrder = [...data.scored, ...data.tier].map((s) => s.productId);
  const tierIds = new Set(data.tier.map((t) => t.productId));
  // To the filter, a tier product is "can't tell", with decide's own reasons for it.
  const decidedHeld = [
    ...data.held,
    ...data.tier.map((t) => ({
      productId: t.productId,
      group: "cant_tell" as const,
      reasons: t.reasons,
    })),
  ];
  const rules = data.rules.map((r) => ({ ...r, active: choices.rulesOn[r.id] ?? r.active }));
  const everyone = [...decidedOrder, ...data.held.map((h) => h.productId)];
  // Without what the filter read (a result from before 1.10.0), decide's own groups stand.
  const filtered = data.canRefilter
    ? refilter({ ...data, held: decidedHeld }, choices.budget, rules, everyone)
    : new Map(
        everyone.map((id) => {
          const h = decidedHeld.find((x) => x.productId === id);
          const held = h ? { group: h.group, reasons: h.reasons, attribute: null } : null;
          return [id, { held, blocked: new Set<string>() }] as const;
        }),
      );
  const heldOf = (id: string) => filtered.get(id)?.held ?? null;
  const letIn = data.held.map((h) => h.productId).filter((id) => !heldOf(id));

  const weights = data.weights.map((w) => ({
    key: w.criterionId,
    weight: choices.weights[w.criterionId] ?? 0,
  }));
  const allZero = weights.every((w) => w.weight === 0);
  const sameWeights = data.weights.every((w) => (choices.weights[w.criterionId] ?? 0) === w.weight);
  const original = new Map(decidedOrder.map((id, i) => [id, i]));
  /* v8 ignore next -- unreachable: every product looked up is in the original list */
  const at = (id: string) => original.get(id) ?? Number.MAX_SAFE_INTEGER;
  // Each product decide scored, checked or not, goes where the filter now puts it: passing, with the checked ones;
  // held only by what it can't check, in the tier; failing, out. Each pool is scored on its own, as decide does.
  const decided = [...data.scored, ...data.tier];
  const checkedPool = decided.filter((s) => !heldOf(s.productId));
  const tierPool = decided.filter((s) => heldOf(s.productId)?.group === "cant_tell");
  const asDecided = (pool: Scored[], ids: (id: string) => boolean) =>
    sameWeights && pool.every((s) => ids(s.productId));
  const checkedRows = ordered(
    checkedPool,
    weights,
    allZero,
    asDecided(checkedPool, (id) => !tierIds.has(id)),
    at,
  );
  const ranks = ordered(
    tierPool,
    weights,
    allZero,
    asDecided(tierPool, (id) => tierIds.has(id)),
    at,
  );
  // As decide does: a tier with a product it can't score on these weights is not ranked; it goes back to "can't tell".
  const tierRows = !allZero && ranks.some((r) => r.score === null) ? [] : ranks;
  const unranked = new Set(tierRows.length ? [] : ranks.map((r) => r.productId));
  // Every row is a product decide ranked, checked or in its tier, so each has a place in decide's order.
  const move = (id: string, i: number) => original.get(id)! - i;
  const shown = checkedRows.map((row, i) => ({ ...row, move: move(row.productId, i) }));
  const tier = tierRows.map((row, i) => {
    const h = heldOf(row.productId)!;
    return {
      ...row,
      move: move(row.productId, shown.length + i),
      reasons: h.reasons,
      attribute: h.attribute,
    };
  });

  const scoredIds = new Set(decided.map((s) => s.productId));
  const held = everyone.flatMap((id) => {
    const h = heldOf(id);
    // A product decide scored and the filter can't check stays ranked, in the tier, unless the tier can't be ranked.
    const inTier = h?.group === "cant_tell" && scoredIds.has(id) && !unranked.has(id);
    return h && !inTier ? [{ productId: id, ...h }] : [];
  });
  // As decide's hint: with no checked product, whatever the tier holds.
  const nothingShown = shown.length === 0 && letIn.length === 0 && everyone.length > 0;
  const budget = choices.budget;
  return {
    changed: !isOriginal(data, choices),
    allZero,
    shown,
    tier,
    letIn,
    filteredOut: held
      .filter((h) => h.group === "filtered_out")
      .map(({ productId, reasons }) => ({ productId, reasons })),
    cantTell: held
      .filter((h) => h.group === "cant_tell")
      .map(({ productId, reasons, attribute }) => ({ productId, reasons, attribute })),
    hint: nothingShown
      ? relaxationHint(
          everyone.map(
            /* v8 ignore next -- unreachable: every id has a filter entry */
            (id) => filtered.get(id)?.blocked ?? new Set<string>(),
          ),
          budget,
          rules.filter((r) => r.active),
          data.exclusions,
        )
      : null,
  };
}

export { moveText } from "./moves";

/** decide's own groups at the original budget and rules, for a check that the browser reads them as decide did. */
export function originalGroups(data: RerankData) {
  return Object.fromEntries(
    [...data.scored, ...data.tier, ...data.held].map(({ productId: id }) => [
      id,
      grouped(checksFor(data.checked[id], data.budget, data.rules)),
    ]),
  );
}
