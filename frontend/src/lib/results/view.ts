/** Plain helpers for the brief and results screens (no components, so fast refresh keeps working). */
import { describeBudget } from "@/lib/request/format";
import type { Brief } from "@/lib/request/types";
import { inSentence } from "@/lib/text";
import type { ProductResult, ResearchInput, RubricItem } from "./types";

/** A price older than this may have changed (the contract's PRICE_STALE_AFTER, backend/app/contracts/commerce.py). */
export const PRICE_STALE_AFTER_MS = 24 * 60 * 60 * 1000;

/**
 * When prices were checked, for the page's footer: the newest time among the shown products' offers that have a
 * price. Null when no shown offer has one, so the page never claims a check that found no price (S4-30).
 */
export function newestPriceTime(products: ProductResult[]): string | null {
  let newest: { iso: string; at: number } | null = null;
  for (const o of products.flatMap((p) => p.offers)) {
    const at = o.price != null && o.checkedAt ? Date.parse(o.checkedAt) : Number.NaN;
    if (!Number.isNaN(at) && (newest === null || at > newest.at))
      newest = { iso: o.checkedAt!, at };
  }
  return newest?.iso ?? null;
}

/**
 * A day as a card says it, such as "15 Nov"; null with no usable time. In UTC, as the drawer's "Checked 15 Nov
 * 2026" is, so one source never has two days.
 */
export function shortDay(iso: string | null | undefined): string | null {
  const d = iso ? new Date(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return null;
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });
}

/**
 * The one staleness rule, the same as the backend's Offer.is_stale(): older than 24 hours is stale, and exactly
 * 24 hours is not. With no usable as-of time the answer is null, because a guess either way would be a claim.
 */
export function isPriceStale(asOf: string | null | undefined, now: number): boolean | null {
  const checked = asOf ? Date.parse(asOf) : Number.NaN;
  if (Number.isNaN(checked)) return null;
  return now - checked > PRICE_STALE_AFTER_MS;
}

/**
 * When a price was checked, as the card says it: "as of 2:15 pm" today, "as of 3 Oct, 2:15 pm" another day.
 * Null with no usable time, so the card says it doesn't know rather than guess.
 */
export function asOfText(iso: string | null | undefined, now: number): string | null {
  const checked = iso ? new Date(iso) : null;
  if (!checked || Number.isNaN(checked.getTime())) return null;
  const time = checked.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
  const today = new Date(now).toDateString() === checked.toDateString();
  if (today) return `as of ${time}`;
  const day = checked.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
  return `as of ${day}, ${time}`;
}

/** A product's data coverage in words. A missing figure is never shown as 0%. */
export function coverageText(percent: number | null | undefined): string {
  return percent == null || !Number.isFinite(percent)
    ? "Coverage not known"
    : `Data coverage ${Math.round(percent)}%`;
}

/**
 * Where focus goes when "Stop research?" closes: back to the control that opened it, or, if that is gone or can't
 * take focus (hidden at this screen size, say), to the page's main heading. Never the page body.
 */
export function giveFocusBack(opener: HTMLElement | null) {
  if (opener && opener !== document.body) {
    opener.focus();
    if (document.activeElement === opener) return;
  }
  document.querySelector<HTMLElement>("main h1")?.focus();
}

export function mustHavesOf(brief: Brief): string[] {
  const budget = describeBudget(brief.budget);
  return [...(budget ? [`Budget: ${budget}`] : []), ...brief.mustHaves];
}

/** What a search needs from the brief: the same when it starts and when a reload picks it up. */
export function researchInput(
  sessionId: string,
  brief: Brief,
  rubric: RubricItem[],
  scenario?: string | undefined,
): ResearchInput {
  return {
    sessionId,
    category: inSentence(brief.product ?? "product"),
    rubric,
    mustHaves: mustHavesOf(brief),
    exclusions: brief.exclusions,
    scenario,
  };
}

/**
 * Keeps only the latest of several answers on their way. Each request takes a token with next(); its answer is
 * used only while isCurrent(token). cancel() drops every answer still on its way (the drawer was closed).
 */
export function latestOnly() {
  let current = 0;
  return {
    next: () => ++current,
    isCurrent: (token: number) => token === current,
    cancel: () => {
      current += 1;
    },
  };
}

/** Why a quote isn't shown, when nothing more is said. Reddit's words are not kept in saved results (D-53). */
export const WITHHELD = {
  reddit: "Reddit's words aren't kept in saved results. Open the link to read them on Reddit.",
  other: "The quote wasn't kept.",
} as const;

function dayOf(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

/** "Published 3 Oct 2026" when the source says when, else "Checked 3 Oct 2026" from when it was read. */
export function sourceDateLabel(
  published: string | null | undefined,
  fetched: string | null | undefined,
): string | null {
  const day = dayOf(published);
  if (day) return `Published ${day}`;
  const checked = dayOf(fetched);
  return checked ? `Checked ${checked}` : null;
}

export function formatCheckTime(iso: string | null | undefined) {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  });
}

/**
 * The score others are measured from after a change, as decide gives gap_to_leader: the first product's with a score,
 * checked or, with none checked, the unchecked tier's (D-103). Null when none has one.
 */
export function leaderScore(rows: { score: number | null }[]): number | null {
  return rows.find((r) => r.score !== null)?.score ?? null;
}

/** Points behind the leader, to 2 places; null when either score is missing, never a made-up 0. */
export function gapBehind(leader: number | null, score: number | null | undefined): number | null {
  return leader === null || score == null
    ? null
    : Math.round(Math.max(0, leader - score) * 100) / 100;
}

/**
 * The reasons a card already holds, when a re-rank gives the same words, so its body isn't drawn again (US-23);
 * else the new ones.
 */
export function sameReasons(kept: string[] | undefined, now: string[]): string[] {
  return kept?.length === now.length && kept.every((r, i) => r === now[i]) ? kept : now;
}

/** Names of products sharing this product's rank. Never invents a tie-break. */
export function tiesFor(products: ProductResult[], p: ProductResult) {
  if (p.rank == null) return [];
  return products.filter((o) => o !== p && o.rank === p.rank).map((o) => o.name);
}

export interface TieGroup {
  rank: number;
  products: ProductResult[];
  /** Every criterion the tied products name, so none is picked over another. Empty when none is named. */
  criteria: string[];
}

/** The products that share a rank, one group per rank, best rank first. */
export function tieGroups(products: ProductResult[]): TieGroup[] {
  const byRank = new Map<number, ProductResult[]>();
  for (const p of products) {
    if (p.rank != null) byRank.set(p.rank, [...(byRank.get(p.rank) ?? []), p]);
  }
  return [...byRank]
    .filter(([, group]) => group.length > 1)
    .sort(([a], [b]) => a - b)
    .map(([rank, group]) => ({
      rank,
      products: group,
      criteria: [...new Set(group.flatMap((p) => p.separatingCriterion ?? []))],
    }));
}

/** 1 -> "1st", 2 -> "2nd", 11 -> "11th", 23 -> "23rd". */
export function ordinal(n: number): string {
  const lastTwo = n % 100;
  if (lastTwo >= 11 && lastTwo <= 13) return `${n}th`;
  return `${n}${["th", "st", "nd", "rd"][n % 10] ?? "th"}`;
}
