import { apiConfig, createApiClient } from "@/lib/api/client";
import { bearerSource } from "@/lib/auth/service";
import { ShareError, type ShareService } from "./types";

let service: ShareService | null = null;

/**
 * The service, fetched as its own chunk on first use, as the account service is: a page carries only this small shell,
 * and mock mode never downloads the live adapter (D-45 budgets). A chunk that fails to load is the network failing.
 */
function lazyService(isMock: boolean, load: () => Promise<ShareService>): ShareService {
  let loaded: Promise<ShareService> | null = null;
  const adapter = () =>
    (loaded ??= load().catch(() => {
      loaded = null;
      throw new ShareError("network");
    }));
  return {
    isMock,
    create: async (searchId) => (await adapter()).create(searchId),
    revoke: async (searchId) => (await adapter()).revoke(searchId),
    open: async (token) => (await adapter()).open(token),
  };
}

/** Single entry point for the UI: the mock, or the backend when VITE_API_MODE is "live". */
export function getShareService(): ShareService {
  const config = apiConfig();
  const origin = () => window.location.origin;
  service ??=
    config.mode === "live"
      ? lazyService(false, () =>
          import("./liveAdapter").then((m) =>
            m.createLiveShareService(
              createApiClient(config.baseUrl, undefined, bearerSource),
              // Opening a link asks nobody who they are: no token goes with it.
              createApiClient(config.baseUrl),
              origin,
            ),
          ),
        )
      : lazyService(true, () =>
          import("./mockService").then((m) => m.createMockShareService(150, origin)),
        );
  return service;
}

/** For tests: use this service instead. */
export function setShareServiceForTests(next: ShareService | null): void {
  service = next;
}
