import { Link } from "@tanstack/react-router";
import type { VariantProps } from "class-variance-authority";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/utils";
import { pillButton } from "./pill-button";

type PillProps = ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof pillButton>;
export function PillButton({ className, variant, size, ...props }: PillProps) {
  return <button className={cn(pillButton({ variant, size }), className)} {...props} />;
}

/** The small capital label above a page's heading (the reference's eyebrow). */
export function Badge({ children }: { children: ReactNode }) {
  return <span className="eyebrow inline-flex items-center">{children}</span>;
}

export function SectionHeading({
  eyebrow,
  title,
  description,
}: {
  eyebrow?: string;
  title: ReactNode;
  description?: string;
}) {
  return (
    <div className="max-w-2xl">
      {eyebrow && <p className="eyebrow mb-4">{eyebrow}</p>}
      <h2 className="font-serif text-[2rem] leading-[1.15] tracking-[-0.01em] text-foreground md:text-[2.5rem] md:leading-[1.2]">
        {title}
      </h2>
      {description && (
        <p className="mt-4 text-base leading-relaxed text-muted-foreground md:text-lg">
          {description}
        </p>
      )}
    </div>
  );
}

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <div
      className={cn(
        "interactive-card rounded-xl border border-border bg-card p-6 shadow-[var(--shadow-lift)]",
        className,
      )}
    >
      {children}
    </div>
  );
}

export function BrandMark({ to = "/" as const }: { to?: "/" }) {
  return (
    <Link to={to} className="flex min-h-11 items-center gap-2.5" aria-label="ShopSense home">
      <span className="grid h-8 w-8 place-items-center rounded-lg bg-cta text-cta-foreground">
        <svg
          viewBox="0 0 24 24"
          className="h-4 w-4"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          aria-hidden
        >
          <path d="M5 8h14l-1.2 11H6.2L5 8Z" />
          <path d="M9 8V6a3 3 0 0 1 6 0v2" />
          <circle cx="12" cy="14" r="2" />
        </svg>
      </span>
      <span className="text-[1.375rem] font-semibold tracking-[-0.03em] text-foreground">
        ShopSense
      </span>
    </Link>
  );
}
