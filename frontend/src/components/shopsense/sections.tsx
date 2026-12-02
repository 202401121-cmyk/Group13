/**
 * The page-building blocks of the S6-26 redesign, after the reference's patterns (docs/frontend-design.md): a framed
 * band, a stat strip, a feature list, a chip row, a bordered promise grid, and a row of check-marked
 * tiles. Pages compose these instead of styling their own.
 */
import type { ComponentType, ReactNode } from "react";
import { CircleCheck } from "lucide-react";
import { cn } from "@/lib/utils";

type Icon = ComponentType<{ className?: string }>;

/** A band of the page between the frame's rules, with the content width inside. */
export function FramedSection({
  children,
  className,
  inner,
  ...rest
}: {
  children: ReactNode;
  className?: string;
  /** Classes for the content box inside the frame. */
  inner?: string;
  id?: string;
  "aria-label"?: string;
  "aria-labelledby"?: string;
  "data-reveal"?: boolean;
}) {
  return (
    <section className={cn("section-frame", className)} {...rest}>
      <div className={cn("page-container py-16 md:py-20", inner)}>{children}</div>
    </section>
  );
}

/** A heading beside a row of labelled figures: the label in small capitals, the figure in its pill. */
export function StatStrip({
  title,
  items,
  titleId,
}: {
  title: string;
  titleId?: string;
  items: { label: string; value: ReactNode }[];
}) {
  return (
    <div className="flex flex-col gap-8 lg:flex-row lg:items-center lg:gap-16">
      <h2
        id={titleId}
        className="shrink-0 font-serif text-[1.75rem] leading-tight tracking-[-0.01em] text-foreground md:text-[2rem]"
      >
        {title}
      </h2>
      <dl className="flex flex-col gap-5 sm:flex-row sm:flex-wrap sm:items-center sm:gap-x-10 sm:gap-y-4">
        {items.map((item) => (
          // A div in a <dl> may hold only <dt> then <dd>.
          <div key={item.label} className="flex items-center gap-2">
            <dt className="eyebrow tracking-[0.14em]">{item.label}</dt>
            <dd className="stat-pill">{item.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** Rows of an icon, a title and a line, between hairlines. */
/** `label` is an optional small capital line above an item's title, such as a step's number. */
export function FeatureList({
  items,
}: {
  items: { icon: Icon; title: string; text: string; label?: string }[];
}) {
  return (
    <ul className="border-t border-border">
      {items.map((item) => (
        <li key={item.title} className="flex gap-4 border-b border-border py-6">
          <item.icon className="mt-1 h-5 w-5 shrink-0 text-muted-foreground" aria-hidden />
          <div>
            {item.label && <p className="eyebrow mb-1.5">{item.label}</p>}
            <h3 className="font-medium text-foreground">{item.title}</h3>
            <p className="mt-1 text-muted-foreground md:text-[17px]">{item.text}</p>
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Small bordered labels in a row. */
export function ChipRow({ items, label }: { items: readonly string[]; label?: string }) {
  return (
    <ul className="flex flex-wrap gap-2.5" aria-label={label}>
      {items.map((item) => (
        <li
          key={item}
          className="rounded-lg border border-border bg-card px-2.5 py-1.5 text-[13px] text-muted-foreground"
        >
          {item}
        </li>
      ))}
    </ul>
  );
}

/** A grid of promises, each in a cell of one bordered table: icon, title and line. */
export function PromiseGrid({ items }: { items: { icon: Icon; title: string; text: string }[] }) {
  return (
    <ul className="grid border-l border-t border-border sm:grid-cols-2 lg:grid-cols-4">
      {items.map((item) => (
        <li key={item.title} className="border-b border-r border-border p-7 lg:p-8">
          <item.icon className="h-5 w-5 text-muted-foreground" aria-hidden />
          <h3 className="mt-6 font-medium text-foreground">{item.title}</h3>
          <p className="mt-2 leading-relaxed text-muted-foreground">{item.text}</p>
        </li>
      ))}
    </ul>
  );
}

/** Tiles that each hold a fact the app keeps to, with a check. */
export function BadgeRow({ items, label }: { items: readonly string[]; label: string }) {
  return (
    <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6" aria-label={label}>
      {items.map((item) => (
        <li
          key={item}
          className="flex min-h-24 flex-col items-center justify-center gap-2 rounded-xl border border-border bg-card px-3 py-4 text-center text-sm text-foreground"
        >
          <CircleCheck className="h-4 w-4 text-success" aria-hidden />
          {item}
        </li>
      ))}
    </ul>
  );
}
