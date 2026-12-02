import { useCallback, useEffect, useState } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";
import { Share2 } from "lucide-react";
import { PageShell } from "@/components/shopsense/PageShell";
import { PillButton } from "@/components/shopsense/ui";
import { pillButton } from "@/components/shopsense/pill-button";
import { Notice } from "@/components/results/primitives";
import { ResultsView } from "@/components/results/ResultsView";
import { getShareService } from "@/lib/share/service";
import { SHARE_MESSAGES, ShareError, type SharedView } from "@/lib/share/types";
import { inSentence, keyInWords } from "@/lib/text";

/**
 * A shared result (US-37, D-110): read-only, for anyone with the link, with no account. It shows the products, their
 * scores and confidence, each value's sources and the coverage note: never what the person who shared it typed or
 * answered. A link that was turned off, is past its 30 days or never existed all say the same. Search engines are asked
 * not to list it. This page's code is its own chunk: no other page carries it.
 */
export const Route = createFileRoute("/shared/$token")({
  head: () => ({
    meta: [
      { title: "Shared results — ShopSense" },
      { name: "description", content: "Shopping results someone shared with you, read-only." },
      { name: "robots", content: "noindex, nofollow" },
      { name: "referrer", content: "no-referrer" },
    ],
  }),
  component: SharedRoute,
});

type Load =
  | { phase: "loading" }
  | { phase: "gone"; message: string }
  | { phase: "error"; message: string }
  | { phase: "ready"; shared: SharedView };

function day(ms: number): string {
  return new Intl.DateTimeFormat("en-IN", { dateStyle: "long" }).format(ms);
}

function SharedRoute() {
  const { token } = Route.useParams();
  return (
    <PageShell>
      <div className="mx-auto max-w-4xl px-5 pb-16 pt-12 md:px-8 md:pb-20 md:pt-16">
        <Shared key={token} token={token} />
      </div>
    </PageShell>
  );
}

function Shared({ token }: { token: string }) {
  const [load, setLoad] = useState<Load>({ phase: "loading" });

  const open = useCallback(() => {
    setLoad({ phase: "loading" });
    getShareService()
      .open(token)
      .then(
        (shared) => setLoad({ phase: "ready", shared }),
        (e: unknown) => {
          if (e instanceof ShareError && e.kind === "linkGone")
            return setLoad({ phase: "gone", message: e.message });
          setLoad({
            phase: "error",
            message: e instanceof ShareError ? e.message : SHARE_MESSAGES.unknown,
          });
        },
      );
  }, [token]);

  useEffect(open, [open]);

  if (load.phase === "loading") {
    return (
      <p role="status" className="text-muted-foreground">
        Opening the shared results…
      </p>
    );
  }
  if (load.phase === "gone") {
    return (
      <section aria-labelledby="shared-title">
        <h1
          id="shared-title"
          className="font-serif text-[2.5rem] leading-[1.1] tracking-[-0.02em] text-foreground md:text-[3.5rem]"
        >
          This link doesn't work
        </h1>
        <p className="mt-4 text-lg text-muted-foreground">{load.message}</p>
        <p className="mt-2 text-lg text-muted-foreground">
          Ask the person who shared it for a new link, or start your own search.
        </p>
        <Link to="/" className={`${pillButton()} mt-8 min-h-11`}>
          Start a search
        </Link>
      </section>
    );
  }
  if (load.phase === "error") {
    return (
      <section aria-labelledby="shared-title">
        <h1
          id="shared-title"
          className="font-serif text-[2.5rem] leading-[1.1] tracking-[-0.02em] text-foreground md:text-[3.5rem]"
        >
          Shared results
        </h1>
        <div className="mt-6">
          <Notice
            tone="error"
            action={
              <PillButton type="button" size="sm" onClick={open}>
                Try again
              </PillButton>
            }
          >
            {load.message}
          </Notice>
        </div>
      </section>
    );
  }

  const { shared } = load;
  const kind = shared.category ? inSentence(keyInWords(shared.category)) : null;
  return (
    <ResultsView
      result={shared.result}
      heading={kind ? `Shared ${kind} results` : "Shared results"}
      sessionId={null}
      fileName={shared.category}
      before={
        <div className="mt-5 flex items-start gap-3 rounded-xl border border-border bg-card p-4 sm:p-5">
          <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-primary-soft text-primary-soft-foreground">
            <Share2 className="h-4 w-4" aria-hidden />
          </span>
          <p className="break-words text-muted-foreground">
            Someone shared these results with you. They are read-only. The search finished{" "}
            {day(shared.finishedAt)}, and this link works until {day(shared.expiresAt)}.
          </p>
        </div>
      }
    />
  );
}
