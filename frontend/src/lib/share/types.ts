/**
 * A read-only share link for a saved search (US-37, D-110).
 *
 * The signed-in owner makes a link (POST /api/me/searches/{id}/share) and can turn it off (DELETE). Anyone with the
 * link opens the results at /shared/<token> with no account (GET /api/share/{token}). A link works for 30 days. Only a
 * hash of its token is kept, so the address is shown once, when it is made; making a new one turns the old one off.
 * A shared result shows the products, the evidence and the sources: never what the shopper typed or answered.
 */
import type { ResearchResult } from "@/lib/results/types";

/** A link just made: the full address to copy, and when it stops working (ms since the epoch). */
export interface ShareLinkView {
  url: string;
  expiresAt: number;
}

/** A shared search, opened. */
export interface SharedView {
  /** The kind of product, such as "laptop"; null when the search didn't say. */
  category: string | null;
  /** When the search finished, ms since the epoch. */
  finishedAt: number;
  /** When the link stops working, ms since the epoch. */
  expiresAt: number;
  result: ResearchResult;
}

export interface ShareService {
  readonly isMock: boolean;
  /** The owner makes a link to one of their saved searches. A new one turns the old one off. */
  create(searchId: string): Promise<ShareLinkView>;
  /** The owner turns the link off. Fine when there is none. */
  revoke(searchId: string): Promise<void>;
  /** Anyone opens a link, with no sign-in. */
  open(token: string): Promise<SharedView>;
}

export type ShareErrorKind =
  "signedOut" | "notFound" | "linkGone" | "unavailable" | "network" | "unknown";

export const SHARE_MESSAGES = {
  signedOut: "Please sign in to share your saved searches.",
  notFound: "We couldn't find that saved search.",
  linkGone:
    "This shared link doesn't work. It may have been turned off, or it is more than 30 days old.",
  unavailable: "Sharing isn't available right now. Please try again in a minute.",
  network: "We couldn't reach ShopSense. Check your connection and try again.",
  unknown: "Something went wrong. Please try again.",
} as const satisfies Record<ShareErrorKind, string>;

export class ShareError extends Error {
  constructor(
    public readonly kind: ShareErrorKind,
    message: string = SHARE_MESSAGES[kind],
  ) {
    super(message);
    this.name = "ShareError";
  }
}

/** A link's token as the backend makes them: 22 URL-safe characters (128 random bits). Anything else isn't one. */
export const SHARE_TOKEN = /^[A-Za-z0-9_-]{22}$/;

/** The shared page's address for a token, on this site. */
export const sharedPath = (token: string) => `/shared/${token}`;
