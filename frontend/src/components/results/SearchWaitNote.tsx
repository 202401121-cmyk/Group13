import { searchWaitText } from "@/lib/results/searchWait";

/**
 * "You can search again in N seconds", counting down (US-47). A timer role is never read out at each tick; the
 * error above it says what happened. Nothing is drawn once the wait is over.
 */
export function SearchWaitNote({ seconds }: { seconds: number }) {
  if (seconds <= 0) return null;
  return (
    <p role="timer" className="mt-4 text-sm font-medium text-foreground">
      {searchWaitText(seconds)}
    </p>
  );
}
