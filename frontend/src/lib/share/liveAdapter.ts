/**
 * The live share service (US-37, D-110). Making and turning off a link goes with the owner's token; opening one goes
 * with none, as a guest would. Every answer is checked against its contract (ShareLink, SharedResult) before use.
 *
 * Making or turning off: 401 is signed out, 404 not theirs (or gone), 503 the database can't be reached. Opening: 404
 * is a link that is unknown, turned off or past its 30 days (all alike), 503 the database can't be reached.
 */
import { ApiError, TIMEOUTS, type ApiClient } from "@/lib/api/client";
import { checkContract } from "@/lib/api/schemas";
import { SAVED_SEARCH_ID } from "@/lib/account/types";
import { resultFromShared } from "@/lib/results/liveAdapter";
import { SHARE_MESSAGES, SHARE_TOKEN, ShareError, type ShareService } from "./types";

function asShareError(e: unknown, notFound: "notFound" | "linkGone"): ShareError {
  if (e instanceof ShareError) return e;
  if (!(e instanceof ApiError)) return new ShareError("unknown");
  if (e.status === 401) return new ShareError("signedOut");
  if (e.status === 404) return new ShareError(notFound);
  if (e.status === 503) return new ShareError("unavailable");
  if (e.kind === "network" || e.kind === "timeout") return new ShareError("network");
  return new ShareError("unknown", e.kind === "bad_response" ? e.message : SHARE_MESSAGES.unknown);
}

function sharePath(searchId: string): string {
  if (!SAVED_SEARCH_ID.test(searchId)) throw new ShareError("notFound");
  return `/api/me/searches/${searchId}/share`;
}

/**
 * `owner` sends the signed-in shopper's token; `anyone` sends none. `origin` is this site's, for the full address.
 */
export function createLiveShareService(
  owner: ApiClient,
  anyone: ApiClient,
  origin: () => string,
): ShareService {
  const options = { timeoutMs: TIMEOUTS.step };
  return {
    isMock: false,
    async create(searchId) {
      try {
        const link = await checkContract(
          "ShareLink",
          await owner.post(sharePath(searchId), undefined, options),
        );
        return { url: `${origin()}${link.path}`, expiresAt: Date.parse(link.expires_at) };
      } catch (e) {
        throw asShareError(e, "notFound");
      }
    },
    async revoke(searchId) {
      try {
        await owner.delete(sharePath(searchId), options);
      } catch (e) {
        throw asShareError(e, "notFound");
      }
    },
    async open(token) {
      if (!SHARE_TOKEN.test(token)) throw new ShareError("linkGone");
      try {
        const shared = await checkContract(
          "SharedResult",
          await anyone.get(`/api/share/${token}`, options),
        );
        return {
          category: shared.category ?? null,
          finishedAt: Date.parse(shared.finished_at),
          expiresAt: Date.parse(shared.expires_at),
          result: resultFromShared(shared),
        };
      } catch (e) {
        throw asShareError(e, "linkGone");
      }
    },
  };
}
