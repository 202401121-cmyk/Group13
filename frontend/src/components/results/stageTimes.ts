/** How long each stage of a run took, as the research screen watched it (S6-26). */
import { useRef } from "react";
import type { RowState, StageRow } from "@/lib/results/progress";

/** When this screen saw a stage start and end, in ms. Only what it watched happen, never a guess. */
interface Seen {
  started?: number;
  ended?: number;
  /** It was already running when this screen first drew it, so its start was never seen. */
  missed?: boolean;
}

const ENDED: ReadonlySet<RowState> = new Set(["done", "skipped", "failed"]);

/**
 * How long each stage took, as this screen watched it: from the moment it was first shown running to the moment it
 * was first shown ended. A stage that arrived already ended (a reopened stream replays its events), or was already
 * running when the screen first drew (a reload or a search picked up again), gets no time, as we never saw it start.
 * Times come from the clock here, so they are what the shopper waited, not the server's.
 */
export function useStageTimes(rows: StageRow[], now: () => number = Date.now): Map<string, number> {
  const seen = useRef(new Map<string, Seen>());
  const drawn = useRef(false);
  const times = new Map<string, number>();
  for (const row of rows) {
    const mark = seen.current.get(row.key) ?? {};
    if (row.state === "running" && mark.started === undefined) {
      mark.started = now();
      if (!drawn.current) mark.missed = true;
    }
    if (ENDED.has(row.state) && mark.ended === undefined) mark.ended = now();
    seen.current.set(row.key, mark);
    if (
      !mark.missed &&
      mark.started !== undefined &&
      mark.ended !== undefined &&
      mark.ended >= mark.started
    )
      times.set(row.key, mark.ended - mark.started);
  }
  drawn.current = true;
  return times;
}

/** A stage's time in words: "under 1 s", "4 s", or "1 m 05 s". */
export function stageTime(ms: number): string {
  const s = Math.round(ms / 1000);
  if (s < 1) return "under 1 s";
  if (s < 60) return `${s} s`;
  return `${Math.floor(s / 60)} m ${String(s % 60).padStart(2, "0")} s`;
}
