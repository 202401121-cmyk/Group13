/**
 * Sharing a saved search with a read-only link (US-37, D-110), for its signed-in owner.
 *
 * "Make a share link" asks the backend for a link that works for 30 days and shows its address once, with "Copy
 * link" and "Turn off this link". Only a hash of the link is kept, so the address can't be shown again later; making a
 * new one turns the old one off, and "Turn off sharing" turns off any earlier link this search has. Anyone with the
 * link sees the products, the evidence and the sources: never what the shopper typed or answered.
 */
import { useRef, useState } from "react";
import { Copy, Link2, Link2Off } from "lucide-react";
import { pillButton } from "@/components/shopsense/pill-button";
import { Notice } from "@/components/results/primitives";
import { getShareService } from "@/lib/share/service";
import { SHARE_MESSAGES, ShareError, type ShareLinkView } from "@/lib/share/types";

type State =
  | { phase: "idle"; note: string }
  | { phase: "working" }
  | { phase: "made"; link: ShareLinkView; note: string }
  | { phase: "error"; message: string };

const OFF = "Sharing is off. Any link you made for this search no longer works.";
const COPIED = "Link copied.";
const COPY_FAILED = "We couldn't copy the link. Select it and copy it yourself.";

function untilDay(ms: number): string {
  return new Intl.DateTimeFormat("en-IN", { dateStyle: "long" }).format(ms);
}

export function SharePanel({
  searchId,
  onSignedOut,
  copy = (text) => navigator.clipboard.writeText(text),
}: {
  searchId: string;
  /** The sign-in is no longer accepted: the page asks the shopper to sign in again. */
  onSignedOut: () => void;
  /** For tests: how the link is copied. */
  copy?: (text: string) => Promise<void>;
}) {
  const [state, setState] = useState<State>({ phase: "idle", note: "" });
  const address = useRef<HTMLInputElement>(null);

  const failed = (e: unknown) => {
    if (e instanceof ShareError && e.kind === "signedOut") return onSignedOut();
    setState({
      phase: "error",
      message: e instanceof ShareError ? e.message : SHARE_MESSAGES.unknown,
    });
  };
  const make = () => {
    setState({ phase: "working" });
    getShareService()
      .create(searchId)
      .then((link) => setState({ phase: "made", link, note: "" }), failed);
  };
  const turnOff = () => {
    setState({ phase: "working" });
    getShareService()
      .revoke(searchId)
      .then(() => setState({ phase: "idle", note: OFF }), failed);
  };
  const copyLink = (link: ShareLinkView) => {
    copy(link.url).then(
      () => setState({ phase: "made", link, note: COPIED }),
      () => {
        address.current?.select();
        setState({ phase: "made", link, note: COPY_FAILED });
      },
    );
  };

  const button = `${pillButton({ variant: "outline", size: "sm" })} min-h-11`;
  return (
    <section
      data-print="hide"
      aria-labelledby="share-title"
      className="mt-5 rounded-xl border border-border bg-card p-4 sm:p-5"
    >
      <h2 id="share-title" className="font-serif text-xl text-foreground">
        Share these results
      </h2>
      <p className="mt-1 text-sm text-muted-foreground">
        Anyone with the link can see the products, scores and sources, without signing in. They
        won't see what you typed or your answers, but they will see how much each thing counted in
        the score. A link works for 30 days.
      </p>

      {state.phase === "made" ? (
        <div className="mt-4 space-y-3">
          <label htmlFor="share-address" className="block text-sm font-semibold text-foreground">
            Your share link (works until {untilDay(state.link.expiresAt)})
          </label>
          <input
            id="share-address"
            ref={address}
            readOnly
            value={state.link.url}
            onFocus={(e) => e.currentTarget.select()}
            className="min-h-11 w-full rounded-lg border border-border bg-background px-3 font-mono text-sm text-foreground"
          />
          <p className="text-sm text-muted-foreground">
            Copy it now: we only keep a code for it, so we can't show it again.
          </p>
          <div className="flex flex-wrap gap-3">
            <button type="button" onClick={() => copyLink(state.link)} className={button}>
              <Copy className="h-4 w-4" aria-hidden />
              Copy link
            </button>
            <button type="button" onClick={turnOff} className={button}>
              <Link2Off className="h-4 w-4" aria-hidden />
              Turn off this link
            </button>
          </div>
        </div>
      ) : (
        <div className="mt-4 flex flex-wrap gap-3">
          <button
            type="button"
            onClick={make}
            disabled={state.phase === "working"}
            className={button}
          >
            <Link2 className="h-4 w-4" aria-hidden />
            Make a share link
          </button>
          <button
            type="button"
            onClick={turnOff}
            disabled={state.phase === "working"}
            className={button}
          >
            <Link2Off className="h-4 w-4" aria-hidden />
            Turn off sharing
          </button>
        </div>
      )}
      {state.phase === "error" && (
        <div className="mt-3">
          <Notice tone="error">{state.message}</Notice>
        </div>
      )}
      <p role="status" className="mt-3 text-sm font-medium text-foreground empty:hidden">
        {state.phase === "working"
          ? "Working on it…"
          : state.phase === "idle" || state.phase === "made"
            ? state.note
            : ""}
      </p>
    </section>
  );
}
