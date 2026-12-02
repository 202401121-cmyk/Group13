/**
 * The live panel (S6-26): a column of step cards, each with its state in a word and an icon, joined by a thread that
 * fills as each step ends. The research page shows a real run's stages with it; the home page uses it for its
 * labelled illustration. A state is never shown by colour alone, and nothing that holds text ever fades (F-13): a new
 * card slides up into place, and the running card's light runs along its edge.
 */
import type { ComponentType, ReactNode } from "react";
import { Check, Loader2, SkipForward, X } from "lucide-react";
import { cn } from "@/lib/utils";

export type StepState = "waiting" | "running" | "done" | "skipped" | "failed";

const LOOK: Record<
  StepState,
  { word: string; cls: string; icon: ComponentType<{ className?: string }> | null }
> = {
  waiting: { word: "Waiting", cls: "border-border bg-muted text-muted-foreground", icon: null },
  running: {
    word: "Running",
    cls: "border-running-border bg-running text-running-foreground",
    icon: Loader2,
  },
  done: { word: "Done", cls: "border-success-border bg-success-soft text-success", icon: Check },
  skipped: {
    word: "Skipped",
    cls: "border-running-border bg-champagne text-champagne-foreground",
    icon: SkipForward,
  },
  failed: {
    word: "Failed",
    cls: "border-destructive/50 bg-card text-destructive",
    icon: X,
  },
};

/** A step's state in one word, with its icon: the running one turns (it stays still for reduced motion). */
export function StateBadge({ state, children }: { state: StepState; children?: ReactNode }) {
  const look = LOOK[state];
  const Icon = look.icon;
  return (
    <span
      className={cn(
        "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-md border px-2 text-[12.5px] font-medium",
        look.cls,
      )}
    >
      {Icon && (
        <Icon
          className={cn(
            "h-3.5 w-3.5",
            state === "running" && "animate-spin motion-reduce:animate-none",
          )}
          aria-hidden
        />
      )}
      {look.word}
      {children}
    </span>
  );
}

/**
 * One step: its number or icon, its title, its state and an optional line under it. `last` leaves off the thread to
 * the next card. Rendered as a list item: put it in an <ol>.
 */
export function StepCard({
  state,
  title,
  detail,
  marker,
  aside,
  last = false,
  current = false,
  className,
}: {
  state: StepState;
  title: ReactNode;
  detail?: ReactNode;
  /** The number or icon at the card's start. */
  marker: ReactNode;
  /** Shown after the state, such as how long the step took. */
  aside?: ReactNode;
  last?: boolean;
  /** Marks the step being worked on now, for screen readers. */
  current?: boolean;
  className?: string;
}) {
  const ended = state === "done" || state === "skipped" || state === "failed";
  return (
    <li className={cn("relative pb-3", className)} aria-current={current ? "step" : undefined}>
      {!last && (
        <span
          className="step-thread"
          style={{ ["--thread-fill" as string]: ended ? 1 : 0 }}
          aria-hidden
        />
      )}
      <div data-state={state} className="step-card flex min-h-13 items-start gap-3 px-3.5 py-3">
        <span
          className={cn(
            "relative z-[1] mt-px grid h-6 w-6 shrink-0 place-items-center rounded-md border font-mono text-xs",
            state === "waiting"
              ? "border-border bg-card text-muted-foreground"
              : "border-foreground/15 bg-card text-foreground",
          )}
          aria-hidden
        >
          {marker}
        </span>
        <div className="min-w-0 flex-1">
          <p className="break-words font-medium text-foreground">{title}</p>
          {detail && (
            <p className="mt-0.5 break-words text-sm leading-relaxed text-muted-foreground">
              {detail}
            </p>
          )}
        </div>
        <span className="flex shrink-0 flex-col items-end gap-1">
          <StateBadge state={state} />
          {aside}
        </span>
      </div>
    </li>
  );
}
