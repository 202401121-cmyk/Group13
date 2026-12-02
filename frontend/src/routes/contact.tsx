import { createFileRoute, Link } from "@tanstack/react-router";
import { ArrowUpRight, Bug, CircleHelp, ShieldCheck } from "lucide-react";
import type { ComponentType, ReactNode } from "react";
import { PageShell } from "@/components/shopsense/PageShell";
import { PageHero } from "@/components/shopsense/PageHero";
import { pillButton } from "@/components/shopsense/pill-button";

export const Route = createFileRoute("/contact")({
  head: () => ({
    meta: [
      { title: "Contact — ShopSense" },
      {
        name: "description",
        content: "How to reach the ShopSense team, report a problem or ask about your data.",
      },
      { property: "og:title", content: "Contact — ShopSense" },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: Contact,
});

/** The project's public repository: where problems are reported and the code can be read. */
const REPOSITORY = "https://github.com/202401121-cmyk/Group13";

function Way({
  icon: Icon,
  title,
  text,
  action,
}: {
  icon: ComponentType<{ className?: string }>;
  title: string;
  text: string;
  action: ReactNode;
}) {
  return (
    <article className="flex flex-col border-b border-r border-border p-7 transition-colors hover:bg-card lg:p-8">
      <Icon className="h-5 w-5 text-muted-foreground" aria-hidden />
      <h2 className="mt-6 text-lg font-medium text-foreground">{title}</h2>
      <p className="mt-2 flex-1 leading-relaxed text-muted-foreground">{text}</p>
      <div className="mt-8">{action}</div>
    </article>
  );
}

const actionCls = pillButton({ variant: "outline", size: "md" });

function Contact() {
  return (
    <PageShell>
      <PageHero
        eyebrow="Contact"
        title="Talk to the team"
        lead="ShopSense is built in the open by IT314 Group 13. The quickest way to reach us is through the project's public repository."
      />
      <section aria-label="Ways to reach us" className="section-frame border-t-0">
        <div className="page-container py-16 md:py-20">
          <div className="grid border-l border-t border-border md:grid-cols-3">
            <Way
              icon={Bug}
              title="Report a problem"
              text="Something broke, or a result looks wrong? Open an issue: say what you searched for and what you expected."
              action={
                <a
                  href={`${REPOSITORY}/issues`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={actionCls}
                >
                  Open an issue <ArrowUpRight className="h-4 w-4" aria-hidden />
                  <span className="sr-only"> (opens in a new tab)</span>
                </a>
              }
            />
            <Way
              icon={CircleHelp}
              title="Ask a question"
              text="Most questions about how ShopSense works, and what it keeps, are answered in the FAQ."
              action={
                <Link to="/faq" className={actionCls}>
                  Read the FAQ
                </Link>
              }
            />
            <Way
              icon={ShieldCheck}
              title="Your data"
              text="What we save for a guest and for a signed-in shopper, where it is stored and who can read it."
              action={
                <Link to="/privacy" className={actionCls}>
                  Read Privacy
                </Link>
              }
            />
          </div>
        </div>
      </section>
    </PageShell>
  );
}
