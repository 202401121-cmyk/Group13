/**
 * The promotional label (US-36, S6-25): a claim quoted from a community comment that may be promotional still counts,
 * for less, and stays on the page. Wherever its quote is shown (the source drawer, the printout and the CSV), it says
 * "May be promotional" and why, in plain words, never by colour alone.
 */
import type { ClaimView, PromotionalReason } from "./types";

export const PROMOTIONAL_LABEL = "May be promotional";

export const PROMOTIONAL_REASON_WORDS: Record<PromotionalReason, string> = {
  links: "contains links",
  repeated_text: "repeated in several comments",
  promotional_wording: "reads like an advert",
};

/** Why this claim may be promotional, in plain words, or null when it isn't flagged. */
export function promotionalWords(
  claim: Pick<ClaimView, "promotional" | "promotionalReason">,
): string | null {
  return claim.promotional && claim.promotionalReason
    ? PROMOTIONAL_REASON_WORDS[claim.promotionalReason]
    : null;
}
