/**
 * The one way the frontend talks to the ShopSense backend (backend/app/main.py, docs/api/presearch.md).
 *
 * - VITE_API_MODE: "mock" (the default) keeps every screen on its mock service; "live" calls the backend.
 * - VITE_API_BASE_URL: where the backend runs, default http://localhost:8000.
 *
 * Every call has a time limit and can be cancelled. Every failure becomes an ApiError whose message is a
 * plain sentence the screen can show as it is: the backend's own `detail` for a 4xx, otherwise ours. A 429 (US-47)
 * also carries the seconds its Retry-After asks to wait.
 * Responses come back as `unknown`; the adapters check them against the contract (./schemas.ts) before use.
 *
 * Signed in (US-30), every call carries `Authorization: Bearer <access token>`, read from the BearerSource at the
 * moment of the call and never kept. A signed-in shopper's search run answers 404 to anyone else (S4-10), so a run
 * route's 404 while signed in gets one retry with a token refreshed through supabase-js, in case the old one had
 * just expired.
 */
import { type PublicEnv, publicEnv } from "@/lib/config";
import { REQUEST_TIMEOUT_MS } from "@/lib/interview/types";
import { RESEARCH_TIMEOUT_MS } from "@/lib/results/types";

export type ApiMode = "mock" | "live";

export interface ApiConfig {
  mode: ApiMode;
  baseUrl: string;
}

export const DEFAULT_BASE_URL = "http://localhost:8000";

/** Time limits, in ms: one interview turn (also intake and criteria), and one whole search. */
export const TIMEOUTS = { step: REQUEST_TIMEOUT_MS, research: RESEARCH_TIMEOUT_MS } as const;

/**
 * Reads the two settings. Anything but "live" means mock, so a typo never calls a backend by accident. They come
 * from src/lib/config.ts, which reads each public key by name, so a build puts no other VITE_ value in the browser.
 */
export function apiConfig(env: PublicEnv = publicEnv()): ApiConfig {
  const mode: ApiMode = env.VITE_API_MODE?.trim().toLowerCase() === "live" ? "live" : "mock";
  const baseUrl = (env.VITE_API_BASE_URL?.trim() || DEFAULT_BASE_URL).replace(/\/+$/, "");
  return { mode, baseUrl };
}

export type ApiErrorKind =
  | "network" // the backend could not be reached
  | "timeout" // no answer within the time limit
  | "expired" // 404: the session has expired (or never existed)
  | "conflict" // 409: a step was called out of order
  | "invalid" // 422: the request or an edit was not valid
  | "limited" // 429: over a rate limit (US-47); retryAfterS says how long to wait
  | "server" // 5xx
  | "bad_response"; // the answer did not match the contract

export const MESSAGES = {
  network: "We couldn't reach ShopSense. Check your connection and try again.",
  timeout: "This is taking longer than expected. Please try again.",
  expired: "This session has expired. Please start a new search.",
  server: "Something went wrong on our side. Please try again.",
  badResponse: "ShopSense sent back something we couldn't read. Please try again.",
  other: "Something went wrong. Please try again.",
  limited:
    "You've started a lot of searches in the last minute. Please wait a little, then try again.",
} as const;

export class ApiError extends Error {
  constructor(
    public readonly kind: ApiErrorKind,
    message: string,
    public readonly status: number | null = null,
    /** A 429's Retry-After, in seconds; null when there was none, or it wasn't a number of seconds. */
    public readonly retryAfterS: number | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface CallOptions {
  timeoutMs: number;
  signal?: AbortSignal | undefined;
  /** A search run's own route: a 404 while signed in is retried once with a refreshed token (S4-10). */
  ownedRun?: boolean | undefined;
  /**
   * A token read earlier, for a call sent as the page goes (US-11): the sign-in may already be gone, and the request
   * is then sent at once, before anything else is awaited. Null sends it as a guest's.
   */
  token?: string | null | undefined;
  /** Keeps the request going after the page has gone (fetch keepalive). */
  keepalive?: boolean | undefined;
}

/** Where the client gets the signed-in shopper's token: src/lib/auth/service.ts. Null for a guest. */
export interface BearerSource {
  token(): Promise<string | null>;
  refreshed(): Promise<string | null>;
}

/** The headers of a call: JSON when it has a body, and the token when the shopper is signed in. */
export function callHeaders(token: string | null, json: boolean): Record<string, string> {
  return {
    ...(json ? { "Content-Type": "application/json" } : {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
}

/**
 * The token, or null for a guest. If the sign-in couldn't be read in time the call fails (D-80: a signed-in shopper's
 * search is never saved without its owner); any other failure to get one sends the call as a guest's.
 */
export async function tokenOf(
  bearer: BearerSource | undefined,
  fresh = false,
): Promise<string | null> {
  if (!bearer) return null;
  try {
    return await (fresh ? bearer.refreshed() : bearer.token());
  } catch (e) {
    if (e instanceof Error && e.name === "SignInNotReady") throw new ApiError("network", e.message);
    return null;
  }
}

export interface ApiClient {
  get(path: string, opts: CallOptions): Promise<unknown>;
  post(path: string, body: unknown, opts: CallOptions): Promise<unknown>;
  put(path: string, body: unknown, opts: CallOptions): Promise<unknown>;
  /** A POST whose answer's headers matter too, such as the rubric route's X-Rubric-Note (US-09). */
  postWithHeaders(
    path: string,
    body: unknown,
    opts: CallOptions,
  ): Promise<{ data: unknown; headers: Headers }>;
  /** A PATCH, with its answer's headers, such as the memory route's X-Memory-Note (US-11). */
  patch(
    path: string,
    body: unknown,
    opts: CallOptions,
  ): Promise<{ data: unknown; headers: Headers }>;
  /**
   * Gives the status too: for a run, 202 and 200 mean different things. A body only where the route needs one, such
   * as DELETE /api/me's confirmation (US-11). A 204 has no body: its `data` is undefined.
   */
  delete(
    path: string,
    opts: CallOptions,
    body?: unknown,
  ): Promise<{ status: number; data: unknown }>;
}

type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

export function createApiClient(
  baseUrl: string,
  fetchImpl: FetchLike = (i, init) => fetch(i, init),
  bearer?: BearerSource,
): ApiClient {
  async function call(
    method: string,
    path: string,
    body: unknown,
    opts: CallOptions,
  ): Promise<{ status: number; data: unknown; headers: Headers }> {
    const timeout = new AbortController();
    const timer = setTimeout(() => timeout.abort(), opts.timeoutMs);
    const onAbort = () => timeout.abort();
    opts.signal?.addEventListener("abort", onAbort);
    let response!: Response; // set by send(), which runs at least once before any read
    let data: unknown;
    const send = async (token: string | null) => {
      // Reading the token takes a moment: a call cancelled (or out of time) meanwhile is never sent.
      timeout.signal.throwIfAborted();
      response = await fetchImpl(baseUrl + path, {
        method,
        headers: callHeaders(token, body !== undefined),
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        ...(opts.keepalive ? { keepalive: true } : {}),
        signal: timeout.signal,
      });
      // The limit covers the body too: an answer that stalls halfway must not leave a screen waiting for ever.
      data = await readJson(response);
    };
    try {
      const token = opts.token !== undefined ? opts.token : await tokenOf(bearer);
      await send(token);
      if (response.status === 404 && token && opts.ownedRun) {
        const fresh = await tokenOf(bearer, true);
        if (fresh) await send(fresh); // once: a second 404 is the run being someone else's, or gone
      }
    } catch (e) {
      if (opts.signal?.aborted) throw e; // the caller cancelled: let them see their own abort
      if (e instanceof ApiError) throw e; // already a sentence for the screen (a sign-in that couldn't be read)
      if (timeout.signal.aborted) throw new ApiError("timeout", MESSAGES.timeout);
      throw new ApiError("network", MESSAGES.network);
    } finally {
      clearTimeout(timer);
      opts.signal?.removeEventListener("abort", onAbort);
    }
    if (!response.ok) throw errorFor(response.status, data, response.headers);
    // 204 No Content is the one success with no body (a deleted preference, US-11).
    if (data === undefined && response.status !== 204)
      throw new ApiError("bad_response", MESSAGES.badResponse, response.status);
    return { status: response.status, data, headers: response.headers };
  }
  const dataOf = async (answer: Promise<{ data: unknown }>) => (await answer).data;
  return {
    get: (path, opts) => dataOf(call("GET", path, undefined, opts)),
    post: (path, body, opts) => dataOf(call("POST", path, body, opts)),
    put: (path, body, opts) => dataOf(call("PUT", path, body, opts)),
    postWithHeaders: async (path, body, opts) => {
      const { data, headers } = await call("POST", path, body, opts);
      return { data, headers };
    },
    patch: (path, body, opts) => call("PATCH", path, body, opts),
    delete: async (path, opts, body) => {
      const { status, data } = await call("DELETE", path, body, opts);
      return { status, data };
    },
  };
}

/** The body, or undefined if it isn't JSON. A connection that fails while it is read isn't a bad answer. */
async function readJson(response: Response): Promise<unknown> {
  try {
    return (await response.json()) as unknown;
  } catch (e) {
    if (e instanceof Error && e.name === "SyntaxError") return undefined;
    throw e;
  }
}

/** The backend's errors are always {"detail": "<one plain sentence>"} (docs/api/presearch.md). */
function detailOf(data: unknown): string | null {
  if (typeof data !== "object" || data === null || !("detail" in data)) return null;
  const detail = (data as { detail: unknown }).detail;
  return typeof detail === "string" && detail.length > 0 && detail.length <= 300 ? detail : null;
}

/** The longest wait a Retry-After may ask for: an hour. A longer one is cut to this. */
export const MAX_RETRY_AFTER_S = 3600;

/** Retry-After as whole seconds, the only form the backend sends, at most an hour; null for anything else. */
export function retryAfterSeconds(headers: Headers): number | null {
  const raw = headers.get("Retry-After")?.trim() ?? "";
  return /^\d+$/.test(raw) ? Math.min(Number(raw), MAX_RETRY_AFTER_S) : null;
}

function errorFor(status: number, data: unknown, headers: Headers): ApiError {
  const detail = detailOf(data);
  if (status === 429) {
    return new ApiError("limited", detail ?? MESSAGES.limited, status, retryAfterSeconds(headers));
  }
  if (status === 404) {
    // FastAPI answers an unknown route with "Not Found"; only the session routes send a sentence.
    return new ApiError(
      "expired",
      detail && detail !== "Not Found" ? detail : MESSAGES.expired,
      status,
    );
  }
  if (status === 409) return new ApiError("conflict", detail ?? MESSAGES.other, status);
  if (status === 422) return new ApiError("invalid", detail ?? MESSAGES.other, status);
  // A 503 is the backend saying it is full, in a sentence written for the shopper. Other 5xx bodies aren't.
  if (status === 503 && detail) return new ApiError("server", detail, status);
  if (status >= 500) return new ApiError("server", MESSAGES.server, status);
  return new ApiError("invalid", detail ?? MESSAGES.other, status);
}

/** A session ID as the contracts and the database define it (SessionId, public.requests). */
export const SESSION_ID_PATTERN = /^sess_[A-Za-z0-9]{6,40}$/;

/** A search run's ID as the contracts define it (SearchRunId). */
export const SEARCH_ID_PATTERN = /^srch_[a-f0-9]{24}$/;
