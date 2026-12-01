/**
 * Mock share links (VITE_API_MODE=mock), with no network. A link is made for one of the mock's saved searches and kept
 * in this browser's localStorage, so another tab, signed out, opens it as someone else would, and a link turned off
 * stops working there too. MOCK_SHARED_TOKEN always opens the mock's first saved search, so the shared page can be
 * shown without making a link first.
 */
import { createMockAccountService, mockSavedSearches } from "@/lib/account/mockService";
import type { ResearchResult } from "@/lib/results/types";
import { ShareError, SHARE_TOKEN, sharedPath, type ShareService } from "./types";

export const MOCK_SHARES_KEY = "shopsense.share.mock";
export const MOCK_SHARED_TOKEN = "mockSharedResultsLink1";
export const SHARE_DAYS_MS = 30 * 24 * 60 * 60 * 1000;
/** The demo link's coverage note, as a real search usually has one: the printout must keep it (US-37). */
export const MOCK_SHARED_NOTE =
  "Sample note: one video site didn't answer in time, so these results use the other sources.";

type Links = Record<string, { searchId: string; expiresAt: number }>;

function read(): Links {
  try {
    const raw = localStorage.getItem(MOCK_SHARES_KEY);
    return raw ? (JSON.parse(raw) as Links) : {};
  } catch {
    return {};
  }
}

function write(links: Links) {
  try {
    localStorage.setItem(MOCK_SHARES_KEY, JSON.stringify(links));
  } catch {
    /* storage is off: the link works in this tab's memory only, as long as nothing reads it back */
  }
}

/** 22 URL-safe characters from 16 random bytes, as the backend makes them. */
export function randomToken(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

/**
 * What the backend's shared result holds, from the mock's full one (as resultFromShared makes it): the products with
 * their values, scores, confidence and sources; no explanations, nothing held back, nothing to re-rank from.
 */
export function readOnly(result: ResearchResult): ResearchResult {
  return {
    ...result,
    searchId: null,
    rerank: null,
    leftOut: [],
    couldntCheck: [],
    relaxation: null,
    saved: true,
    products: result.products.map((p) => ({
      ...p,
      explanation: null,
      explanationParts: [],
      tradeOff: null,
      unverified: [],
      explanationMethod: null,
    })),
  };
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function createMockShareService(
  latency = 150,
  origin: () => string = () => window.location.origin,
): ShareService {
  const known = (searchId: string) => mockSavedSearches().some((s) => s.id === searchId);
  return {
    isMock: true,
    async create(searchId) {
      await wait(latency);
      if (!known(searchId)) throw new ShareError("notFound");
      const token = randomToken();
      const expiresAt = Date.now() + SHARE_DAYS_MS;
      const others = Object.entries(read()).filter(([, link]) => link.searchId !== searchId);
      write({ ...Object.fromEntries(others), [token]: { searchId, expiresAt } }); // a new link turns the old one off
      return { url: `${origin()}${sharedPath(token)}`, expiresAt };
    },
    async revoke(searchId) {
      await wait(latency);
      if (!known(searchId)) throw new ShareError("notFound");
      write(Object.fromEntries(Object.entries(read()).filter(([, l]) => l.searchId !== searchId)));
    },
    async open(token) {
      await wait(latency);
      const first = mockSavedSearches()[0]!;
      const link =
        token === MOCK_SHARED_TOKEN
          ? { searchId: first.id, expiresAt: Date.now() + SHARE_DAYS_MS }
          : SHARE_TOKEN.test(token)
            ? read()[token]
            : undefined;
      if (!link || link.expiresAt <= Date.now()) throw new ShareError("linkGone");
      const saved = await createMockAccountService(0).search(link.searchId);
      const result = readOnly(saved.result);
      return {
        category: saved.category,
        finishedAt: saved.finishedAt,
        expiresAt: link.expiresAt,
        result:
          token === MOCK_SHARED_TOKEN ? { ...result, coverageNote: MOCK_SHARED_NOTE } : result,
      };
    },
  };
}
