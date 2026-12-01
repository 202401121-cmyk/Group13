import { useSyncExternalStore } from "react";
import { MAX_RETRY_AFTER_S } from "@/lib/api/client";

/**
 * How long the shopper must wait before starting another search (US-47). The backend allows 10 search starts a
 * minute (per signed-in shopper, or per network address for a guest) and answers one more with 429 and Retry-After.
 * The wait is the backend's: it is held here from Retry-After, and it counts down once a second, so every start
 * button (the brief page's "Start research", the results page's "Try again") stays off until it reaches 0.
 *
 * It lives in this tab's memory only. A reload forgets it; the backend then simply answers 429 again.
 */

/** When the backend sends a 429 with no usable Retry-After: its window is a minute. */
export const DEFAULT_WAIT_S = 60;
/** A longer wait is cut to this, so a bad value never locks the page for long. */
export const MAX_WAIT_S = MAX_RETRY_AFTER_S;

let until = 0;
let left = 0;
let timer: ReturnType<typeof setTimeout> | null = null;
const listeners = new Set<() => void>();

function tick() {
  timer = null;
  const ms = until - Date.now();
  const next = ms > 0 ? Math.ceil(ms / 1000) : 0;
  if (next !== left) {
    left = next;
    listeners.forEach((l) => l());
  }
  // Wake again as the shown number changes: on the next whole second of what is left.
  if (ms > 0) timer = setTimeout(tick, ms % 1000 || 1000);
}

/**
 * The backend said to wait this many seconds (null: it didn't say). "0" still waits about a second, so the shopper
 * doesn't hit the same limit at once. A shorter wait never cuts one already held.
 */
export function holdSearches(seconds: number | null) {
  const wait =
    seconds === null || !(seconds >= 0)
      ? DEFAULT_WAIT_S
      : Math.min(Math.max(seconds, 1), MAX_WAIT_S);
  until = Math.max(until, Date.now() + wait * 1000);
  if (timer) clearTimeout(timer);
  tick();
}

/** Whole seconds left before another search may start; 0 when one may start now. */
export function searchWaitSeconds(): number {
  return left;
}

/** A tab in the background may run its timers late: coming back to the front, the count catches up at once. */
function wake() {
  if (timer) clearTimeout(timer);
  tick();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  if (listeners.size === 1) document.addEventListener("visibilitychange", wake);
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) document.removeEventListener("visibilitychange", wake);
  };
}

/** The seconds left, for a screen: it draws again each time the number changes. 0 on the server. */
export function useSearchWait(): number {
  return useSyncExternalStore(subscribe, searchWaitSeconds, () => 0);
}

/** "You can search again in 12 seconds." */
export function searchWaitText(seconds: number): string {
  return `You can search again in ${seconds} ${seconds === 1 ? "second" : "seconds"}.`;
}
