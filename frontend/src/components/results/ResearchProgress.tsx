import { StepCard, type StepState } from "@/components/shopsense/live-panel";
import { useVisualMotion } from "@/hooks/useVisualMotion";
import { sourceCounts, stageRows } from "@/lib/results/progress";
import { stageTime, useStageTimes } from "./stageTimes";
import type { ProgressEvent } from "@/lib/results/types";

/**
 * The stages of a run with each one's state, and the sources found so far, per type: the live panel. Every card is a
 * stage the backend runs, in its order, and its state comes only from the run's own events.
 */
export function ResearchProgress({ events }: { events: ProgressEvent[] }) {
  const counts = sourceCounts(events);
  const rows = stageRows(events);
  const times = useStageTimes(rows);
  const motion = useVisualMotion<HTMLDivElement>();
  const looking = rows.some(
    (r) => r.key === "research" && (r.state === "waiting" || r.state === "running"),
  );
  return (
    // A loop container: the running card's light and icon move only while it is on screen (data-motion-loop).
    <div ref={motion} data-motion-loop>
      <ol className="mt-6">
        {rows.map((row, i) => {
          const took = times.get(row.key);
          return (
            <StepCard
              key={row.key}
              state={row.state as StepState}
              marker={i + 1}
              title={row.label}
              detail={row.message}
              current={row.state === "running"}
              last={i === rows.length - 1}
              aside={
                took === undefined ? undefined : (
                  <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                    <span className="sr-only">Took </span>
                    {stageTime(took)}
                  </span>
                )
              }
              {...(row.state === "running" ? { className: "animate-step-in" } : {})}
            />
          );
        })}
      </ol>
      <div className="mt-5 min-h-20 border-t border-border pt-5">
        <h3 className="eyebrow">Sources found</h3>
        {counts.length > 0 ? (
          <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-3 text-sm">
            {counts.map((c) => (
              <li
                key={c.type}
                className="animate-step-in flex items-center gap-2 text-muted-foreground"
              >
                {c.label} <span className="stat-pill tick-figure font-mono">{c.count}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-2 text-sm text-muted-foreground">
            {looking ? "Counted once ShopSense has finished looking." : "None found."}
          </p>
        )}
      </div>
    </div>
  );
}
