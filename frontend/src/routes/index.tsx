import { createFileRoute } from "@tanstack/react-router";
import {
  ArrowRight,
  BadgeCheck,
  CircleHelp,
  EyeOff,
  Link2,
  MessageSquareText,
  Quote,
  Scale,
  ShieldCheck,
  Split,
  Timer,
} from "lucide-react";
import { PageShell } from "@/components/shopsense/PageShell";
import { Badge } from "@/components/shopsense/ui";
import { pillButton } from "@/components/shopsense/pill-button";
import { Typewriter } from "@/components/shopsense/Typewriter";
import { useState } from "react";
import { ResearchInput } from "@/components/shopsense/ResearchInput";
import { ResearchPipeline } from "@/components/shopsense/ResearchPipeline";
import { EvidenceGraph } from "@/components/shopsense/EvidenceGraph";
import { StepDemo } from "@/components/shopsense/StepDemo";
import {
  BadgeRow,
  ChipRow,
  FeatureList,
  FramedSection,
  PromiseGrid,
  StatStrip,
} from "@/components/shopsense/sections";
import { useVisualMotion } from "@/hooks/useVisualMotion";
import { HERO_FONTS, RUPEE_FONTS } from "@/lib/fonts";
import { STAGES } from "@/lib/results/progress";

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "ShopSense — Find the right product, with evidence" },
      {
        name: "description",
        content:
          "AI-powered shopping research that compares products against your needs so you can buy with confidence.",
      },
      { property: "og:title", content: "ShopSense — Find the right product, with evidence" },
      {
        property: "og:description",
        content: "AI-powered shopping research that compares products against your needs.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary_large_image" },
    ],
    links: [...HERO_FONTS, ...RUPEE_FONTS],
  }),
  component: Index,
});

/** What every search keeps to, in figures the app itself sets (the stage list, the Reddit and training rules). */
const PROMISES_IN_FIGURES = [
  { label: "Stages you can watch live", value: STAGES.length },
  { label: "Reddit text kept", value: "24 h at most" },
  { label: "Your words used to train AI", value: "Never" },
  { label: "Products without a source", value: "None" },
];

const steps = [
  {
    icon: MessageSquareText,
    title: "Tell us what matters",
    text: "Describe what you need, your budget and the features you care about, in your own words.",
  },
  {
    icon: Scale,
    title: "Research and compare",
    text: "We read reviews, Reddit and stores, then compare the real trade-offs against your needs.",
  },
  {
    icon: ShieldCheck,
    title: "Choose with confidence",
    text: "Get a clear best match, the reasons behind it, and a source for every fact.",
  },
];

const receipts = [
  {
    icon: Quote,
    title: "The words behind each value",
    text: "Click any value on a result to see the exact quote and the page it came from.",
  },
  {
    icon: Split,
    title: "Both sides when sources disagree",
    text: "If two sources give different values, you see both, each with its own source.",
  },
  {
    icon: CircleHelp,
    title: "Unknown is never zero",
    text: "When we can't find a value, we say so, and it never counts against a product.",
  },
];

/** What ShopSense reads: the kinds of source, and the review sites it reads directly (config/research.yaml). */
const SOURCES = [
  "Reddit threads",
  "Video reviews",
  "Store listings",
  "Makers' own pages",
  "RTINGS",
  "GSMArena",
  "Notebookcheck",
  "Gadgets 360",
  "Digit",
  "91mobiles",
  "Smartprix",
];

const promises = [
  {
    icon: Link2,
    title: "Every claim has a quote",
    text: "Each value keeps its source: the link, the exact words and when we read them.",
  },
  {
    icon: EyeOff,
    title: "Your answers never train AI",
    text: "What you type only goes to AI services that don't learn from what they are sent.",
  },
  {
    icon: Timer,
    title: "Reddit data goes within 24 h",
    text: "Text read from Reddit is kept for a day at most, and usernames only as a scrambled code.",
  },
  {
    icon: BadgeCheck,
    title: "Code ranks, not the AI",
    text: "The AI reads the sources. Plain code scores and ranks, so the same facts give the same order.",
  },
];

const KEPT = [
  "Fonts served by us",
  "Guest searches never linked",
  "Prices checked before you buy",
  "Download your data",
  "Delete your account",
  "Every step has a time limit",
];

/** A result's value with its receipt: the claim, the exact quote and where it came from (an illustration). */
function Receipt() {
  return (
    <div
      role="img"
      aria-label="An illustration: a battery life value, with the quote and the source behind it"
      data-motion-loop
      className="relative mx-auto w-full max-w-md"
    >
      <div
        aria-hidden
        className="rounded-xl border border-border bg-card p-6 shadow-[var(--shadow-lift)]"
      >
        <p className="eyebrow">Example · Battery life</p>
        <div className="mt-3 flex items-end justify-between">
          <p className="font-serif text-4xl text-foreground">11 h 40 m</p>
          <span className="inline-flex h-6 items-center gap-1.5 rounded-md border border-success-border bg-success-soft px-2 text-[12.5px] font-medium text-success">
            Sources agree
          </span>
        </div>
        <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-secondary">
          <div className="bar-fill h-full w-[88%] rounded-full bg-bar-glow" />
        </div>
      </div>
      <div
        aria-hidden
        className="animate-float relative -mt-3 ml-8 mr-[-1rem] rounded-xl border border-border bg-card p-6 shadow-[var(--shadow-float)] sm:ml-14"
      >
        <Quote className="h-5 w-5 text-glow" />
        <p className="mt-3 font-serif text-lg leading-snug text-foreground">
          “On our standard browsing test it lasted eleven hours and forty minutes, well past a full
          workday.”
        </p>
        <div className="mt-4 flex items-center justify-between gap-3 text-sm">
          <span className="text-muted-foreground">Expert review · checked today</span>
          <span className="rounded-md border border-border bg-secondary px-2 py-0.5 text-xs text-secondary-foreground">
            Source kept
          </span>
        </div>
      </div>
    </div>
  );
}

function Index() {
  const motionRef = useVisualMotion<HTMLDivElement>();
  const [heroDone, setHeroDone] = useState(false);
  return (
    <PageShell>
      <div ref={motionRef}>
        <section className="relative overflow-hidden border-b border-frame">
          <div
            className="pointer-events-none absolute inset-0 bg-ambient animate-ambient"
            data-motion-loop
            aria-hidden
          />
          <div className="page-container relative grid items-center gap-14 pb-20 pt-16 md:pt-24 lg:grid-cols-[1.25fr_1fr] lg:gap-10 lg:pb-24">
            <div className="max-w-[46rem]">
              <Badge>Shopping research, with evidence</Badge>
              <Typewriter
                as="h1"
                className="mt-7 font-serif text-[2.75rem] leading-[1.08] tracking-[-0.026em] text-foreground sm:text-[3.25rem] md:text-[3.75rem] md:leading-[1.1] xl:text-[4rem]"
                speed={55}
                onDone={() => setHeroDone(true)}
                segments={[
                  "Find the right product,",
                  { br: true },
                  { text: "with evidence.", as: "em", className: "text-foreground" },
                ]}
              />
              <Typewriter
                className="mt-7 max-w-[38rem] text-lg leading-relaxed text-muted-foreground md:text-xl md:leading-[1.65]"
                speed={14}
                start={heroDone}
                segments={[
                  "Stop jumping between reviews, store pages and videos. ShopSense checks products against what you need, compares what matters, and shows where every fact came from.",
                ]}
              />
              <div className="mt-10 flex flex-wrap items-center gap-3">
                <a href="#how" className={pillButton({ variant: "outline", size: "lg" })}>
                  See how it works
                </a>
                <a href="#start" className={pillButton({ size: "lg" })}>
                  Start researching <ArrowRight className="h-4 w-4" />
                </a>
              </div>
            </div>
            <div className="relative">
              <div className="relative rounded-2xl border border-border bg-background/60 p-4 sm:p-6">
                <div
                  className="bg-blueprint pointer-events-none absolute inset-0 rounded-2xl"
                  aria-hidden
                />
                <p className="eyebrow relative">Example result</p>
                <EvidenceGraph className="relative" />
              </div>
            </div>
          </div>
        </section>

        <section aria-labelledby="figures-title" className="section-frame border-t-0">
          <div className="page-container py-12">
            <StatStrip
              title="Built on evidence"
              titleId="figures-title"
              items={PROMISES_IN_FIGURES}
            />
          </div>
        </section>

        <FramedSection id="how" aria-labelledby="how-title" inner="md:py-24">
          <div className="grid gap-14 lg:grid-cols-[1fr_1fr] lg:gap-20">
            <div data-reveal>
              <p className="eyebrow">How it works</p>
              <h2
                id="how-title"
                className="mt-4 font-serif text-[2rem] leading-[1.15] tracking-[-0.01em] text-foreground md:text-[2.5rem] md:leading-[1.2]"
              >
                Better research. Clearer decisions.
              </h2>
              <p className="mt-5 max-w-lg text-lg leading-relaxed text-muted-foreground">
                Three steps from a vague need to a decision you can defend, with the evidence one
                click away.
              </p>
              <div className="mt-10">
                <FeatureList items={steps.map((s, i) => ({ ...s, label: `STEP 0${i + 1}` }))} />
              </div>
            </div>
            <div data-reveal className="lg:pt-10">
              <StepDemo />
            </div>
          </div>
          <ResearchPipeline />
        </FramedSection>

        <FramedSection aria-labelledby="receipts-title" inner="md:py-24">
          <div className="grid items-center gap-14 lg:grid-cols-[1fr_1fr] lg:gap-20">
            <div data-reveal className="lg:order-2">
              <p className="eyebrow">Evidence, not adjectives</p>
              <h2
                id="receipts-title"
                className="mt-4 font-serif text-[2rem] leading-[1.15] tracking-[-0.01em] text-foreground md:text-[2.5rem] md:leading-[1.2]"
              >
                Every fact comes with its receipt
              </h2>
              <p className="mt-5 max-w-lg text-lg leading-relaxed text-muted-foreground">
                Sources disagree, pages go stale and some values can't be found. ShopSense shows you
                all of it.
              </p>
              <div className="mt-10">
                <FeatureList items={receipts} />
              </div>
              <h2 id="reads-title" className="eyebrow mt-10">
                What ShopSense reads for you
              </h2>
              <div className="mt-4">
                <ChipRow items={SOURCES} label="What ShopSense reads for you" />
              </div>
            </div>
            <div data-reveal className="lg:order-1">
              <Receipt />
            </div>
          </div>
        </FramedSection>

        <FramedSection aria-labelledby="trust-title" inner="md:py-24">
          <div data-reveal className="mx-auto max-w-2xl text-center">
            <p className="eyebrow">Privacy and trust</p>
            <h2
              id="trust-title"
              className="mt-4 font-serif text-[2.25rem] leading-[1.12] tracking-[-0.02em] text-foreground md:text-[3.5rem]"
            >
              Research you can check
            </h2>
            <p className="mt-4 text-lg text-muted-foreground">
              Rules that hold on every search, whoever you are.
            </p>
          </div>
          <div className="mt-12">
            <PromiseGrid items={promises} />
          </div>
          <div className="mt-6">
            <BadgeRow items={KEPT} label="What ShopSense keeps to" />
          </div>
        </FramedSection>

        <section
          id="start"
          data-reveal
          aria-label="Start your research"
          className="band-ink dark relative overflow-hidden"
        >
          <div className="bg-ink-glow pointer-events-none absolute inset-0" aria-hidden />
          <div className="page-container relative py-20 md:py-24">
            <p className="eyebrow mb-6 text-center text-ink-muted">Get started</p>
            <div className="mx-auto max-w-4xl">
              <ResearchInput />
            </div>
          </div>
        </section>
      </div>
    </PageShell>
  );
}
