import type { ReactNode } from "react";

/**
 * The top of a content page (About, Features, FAQ, Contact): an eyebrow, the title and a lead, on the hero's cool wash,
 * closed by the frame's rule (the reference's page hero).
 */
export function PageHero({
  eyebrow,
  title,
  lead,
  children,
}: {
  eyebrow: string;
  title: ReactNode;
  lead: string;
  children?: ReactNode;
}) {
  return (
    <section className="relative overflow-hidden border-b border-frame">
      <div className="bg-ambient pointer-events-none absolute inset-0" aria-hidden />
      <div className="animate-rise page-container relative pb-16 pt-20 md:pb-20 md:pt-24">
        <p className="eyebrow">{eyebrow}</p>
        <h1 className="mt-6 max-w-3xl font-serif text-[2.75rem] leading-[1.08] tracking-[-0.02em] text-foreground md:text-[4rem] md:leading-[1.1]">
          {title}
        </h1>
        <p className="mt-6 max-w-2xl text-lg leading-relaxed text-muted-foreground">{lead}</p>
        {children}
      </div>
    </section>
  );
}
