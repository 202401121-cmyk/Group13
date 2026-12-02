/**
 * The home page's picture of a search (S6-26): the four parts of ShopSense as step cards that run one after another,
 * once, then stay finished. It is an illustration, labelled as one, and shows no numbers: a real search's live steps
 * are on the research page, from the run's own events. It runs only while on screen, ends in under 5 seconds, so it
 * needs no pause button (WCAG 2.2.2), and never runs for reduced motion, which shows every step done.
 */
import { useEffect, useState } from "react";
import { MessageSquareText, Scale, Search, ShieldCheck } from "lucide-react";
import { useVisualMotion } from "@/hooks/useVisualMotion";
import { StepCard, type StepState } from "./live-panel";

export const DEMO_STEPS = [
  {
    icon: MessageSquareText,
    title: "Interview",
    doing: "Asks about your budget and what you need.",
    done: "Your priorities are set.",
  },
  {
    icon: Search,
    title: "Research",
    doing: "Reads reviews, videos, forums and store pages.",
    done: "Every source is kept with its link.",
  },
  {
    icon: ShieldCheck,
    title: "Verify",
    doing: "Checks each value against the exact quote.",
    done: "Each value is tied to its quote.",
  },
  {
    icon: Scale,
    title: "Rank",
    doing: "Scores each product on what matters to you.",
    done: "The best match comes first, with reasons.",
  },
] as const;

/** How long each step runs: four steps take 4.4 s in all. */
export const STEP_MS = 1100;
const ALL_DONE = DEMO_STEPS.length;

function stateOf(index: number, active: number): StepState {
  if (index < active) return "done";
  return index === active ? "running" : "waiting";
}

export function StepDemo() {
  const motion = useVisualMotion<HTMLDivElement>();
  // The server and reduced motion draw the finished picture; the loop starts from the first step.
  const [tick, setTick] = useState<number>(ALL_DONE);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const el = motion.current;
    if (
      !el ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches ||
      !("IntersectionObserver" in window)
    )
      return;
    setTick(0);
    const io = new IntersectionObserver(([entry]) => setVisible(!!entry?.isIntersecting), {
      threshold: 0.2,
    });
    io.observe(el);
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => {
      if (preference.matches) setTick(ALL_DONE);
    };
    preference.addEventListener("change", onChange);
    return () => {
      io.disconnect();
      preference.removeEventListener("change", onChange);
    };
  }, [motion]);

  const finished = tick >= ALL_DONE;
  useEffect(() => {
    if (!visible || finished) return;
    const id = window.setInterval(() => setTick((t) => t + 1), STEP_MS);
    return () => window.clearInterval(id);
  }, [visible, finished]);

  const active = Math.min(tick, ALL_DONE);
  return (
    <div
      ref={motion}
      data-motion-loop
      className="relative rounded-2xl border border-border bg-background/70 p-4 sm:p-6"
    >
      <div className="bg-blueprint pointer-events-none absolute inset-0 rounded-2xl" aria-hidden />
      <p className="eyebrow relative">Illustration · not a live search</p>
      <ol className="relative mt-4" aria-label="How a search runs, as an illustration">
        {DEMO_STEPS.map((step, i) => {
          const state = stateOf(i, active);
          return (
            <StepCard
              key={step.title}
              state={state}
              marker={<step.icon className="h-3.5 w-3.5" />}
              title={step.title}
              detail={state === "done" ? step.done : step.doing}
              last={i === DEMO_STEPS.length - 1}
              {...(state === "running" ? { className: "animate-step-in" } : {})}
            />
          );
        })}
      </ol>
    </div>
  );
}
