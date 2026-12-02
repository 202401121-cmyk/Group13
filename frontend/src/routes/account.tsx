import { lazy, Suspense, useEffect, useState } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";
import {
  ArrowRight,
  Clock,
  Laptop,
  LogOut,
  Search,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import { PageShell } from "@/components/shopsense/PageShell";
import { PillButton } from "@/components/shopsense/ui";
import { pillButton } from "@/components/shopsense/pill-button";
import { Avatar } from "@/components/account/Avatar";
import { MemorySection } from "@/components/account/MemorySection";
import { SignInPrompt } from "@/components/account/SignInPrompt";
import { useAccountName } from "@/hooks/useAccountName";
import { useVisualMotion } from "@/hooks/useVisualMotion";
import { getAccountService } from "@/lib/account/service";
import { AccountError, ACCOUNT_MESSAGES, type SavedPage } from "@/lib/account/types";
import { savedAt } from "@/lib/account/format";
import { getAuthService, useAuth } from "@/lib/auth/service";
import type { AuthUser } from "@/lib/auth/types";
import { keyInWords } from "@/lib/text";

export const Route = createFileRoute("/account")({
  head: () => ({
    meta: [
      { title: "Your profile — ShopSense" },
      {
        name: "description",
        content: "Your ShopSense account: your searches, your data and your sign-in.",
      },
    ],
  }),
  component: Account,
});

function Account() {
  const state = useAuth();
  return (
    <PageShell>
      <div className="relative">
        <div
          className="bg-ambient pointer-events-none absolute inset-x-0 top-0 h-full max-h-[30rem] [mask-image:linear-gradient(to_bottom,black_40%,transparent)]"
          aria-hidden
        />
        <div className="page-container relative pb-16 pt-16 md:pb-20 md:pt-20">
          {state.status === "signedIn" ? (
            <Profile user={state.user} />
          ) : (
            <section aria-labelledby="account-title" className="max-w-2xl">
              <h1
                id="account-title"
                className="font-serif text-[2.5rem] leading-[1.1] tracking-[-0.02em] text-foreground md:text-[3.5rem]"
              >
                Your profile
              </h1>
              <SignInPrompt state={state} returnTo="/account" />
            </section>
          )}
        </div>
      </div>
    </PageShell>
  );
}

const monthYear = (ms: number) =>
  new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric" }).format(ms);

function Profile({ user }: { user: AuthUser }) {
  const name = useAccountName({ status: "signedIn", user });
  const [busy, setBusy] = useState(false);
  const motion = useVisualMotion<HTMLSpanElement>();
  return (
    <>
      <header className="animate-rise flex flex-col items-start gap-6 border-b border-border pb-10 sm:flex-row sm:items-center">
        <span ref={motion} data-motion-loop className="relative grid place-items-center">
          <span
            aria-hidden
            className="animate-orbit absolute -inset-3 rounded-full border border-dashed border-border"
          />
          <Avatar user={user} size="xl" />
        </span>
        <div className="min-w-0">
          <p className="eyebrow">Your profile</p>
          <h1 className="mt-3 break-words font-serif text-[2.5rem] leading-[1.1] tracking-[-0.02em] text-foreground md:text-[3.5rem]">
            {name}
          </h1>
          <div className="mt-4 flex flex-wrap items-center gap-2 text-[13px]">
            {user.email && (
              <span className="rounded-md border border-border bg-card px-2.5 py-1 text-foreground">
                {user.email}
              </span>
            )}
            <span className="rounded-md bg-primary-soft px-2.5 py-1 font-medium text-primary-soft-foreground">
              Signed in with Google
            </span>
            {user.since && (
              <span className="rounded-md border border-border bg-card px-2.5 py-1 text-muted-foreground">
                Member since {monthYear(user.since)}
              </span>
            )}
          </div>
        </div>
      </header>

      <div className="mt-10 grid gap-6 md:grid-cols-[1.25fr_1fr]">
        <SearchesCard userId={user.id} />
        <div className="grid gap-6">
          <section
            aria-labelledby="privacy-title"
            className="rounded-xl border border-border bg-card p-5 sm:p-6"
          >
            <div className="flex items-center gap-3">
              <span className="grid h-10 w-10 place-items-center rounded-lg bg-primary-soft text-primary-soft-foreground">
                <ShieldCheck className="h-5 w-5" aria-hidden />
              </span>
              <h2 id="privacy-title" className="font-serif text-2xl text-foreground">
                Your data
              </h2>
            </div>
            <ul className="mt-4 divide-y divide-border border-y border-border text-sm leading-relaxed text-muted-foreground [&>li]:py-2.5">
              <li>Your searches are saved with your account's ID, never your name or email.</li>
              <li>
                Only you can see them, and a search you began as a guest is never linked to you.
              </li>
              <li>What we remember from your interviews is below. You can change or delete it.</li>
            </ul>
            <Link
              to="/privacy"
              className="mt-3 inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-primary underline-offset-4 hover:underline"
            >
              What we keep, in full <ArrowRight className="h-4 w-4" aria-hidden />
            </Link>
          </section>
          <section
            aria-labelledby="session-title"
            className="rounded-xl border border-border bg-card p-5 sm:p-6"
          >
            <div className="flex items-center gap-3">
              <span className="grid h-10 w-10 place-items-center rounded-lg bg-secondary text-foreground">
                <Laptop className="h-5 w-5" aria-hidden />
              </span>
              <h2 id="session-title" className="font-serif text-2xl text-foreground">
                This browser
              </h2>
            </div>
            <p className="mt-4 text-sm leading-relaxed text-muted-foreground">
              You stay signed in here until you sign out. Signing out also ends your sign-in on
              other devices, and starts a new search.
            </p>
            <PillButton
              type="button"
              variant="outline"
              className="mt-5"
              disabled={busy}
              onClick={() => {
                setBusy(true);
                void getAuthService()
                  .signOut("/")
                  .finally(() => setBusy(false));
              }}
            >
              <LogOut className="h-4 w-4" aria-hidden />
              Sign out
            </PillButton>
          </section>
        </div>
      </div>

      <div className="mt-6 grid gap-6">
        <MemorySection userId={user.id} />
        <DeleteAccount />
      </div>
    </>
  );
}

/** Loaded only when "Delete my account" is pressed, so the dialog library stays out of the page's first load. */
const DeleteAccountDialog = lazy(() => import("@/components/account/DeleteAccountDialog"));

function DeleteAccount() {
  const [open, setOpen] = useState(false);
  return (
    <section
      aria-labelledby="delete-title"
      className="rounded-xl border border-destructive/40 bg-card p-5 sm:p-6 md:p-8"
    >
      <div className="flex items-center gap-3">
        <span className="grid h-10 w-10 place-items-center rounded-lg bg-secondary text-destructive">
          <TriangleAlert className="h-5 w-5" aria-hidden />
        </span>
        <h2 id="delete-title" className="font-serif text-2xl text-foreground">
          Delete your account
        </h2>
      </div>
      <p className="mt-4 max-w-2xl text-sm leading-relaxed text-muted-foreground">
        This deletes your saved searches, everything ShopSense remembers about you, your profile and
        your sign-in. It can't be undone.
      </p>
      <PillButton
        type="button"
        variant="outline"
        className="mt-5 border-destructive/60 text-destructive"
        onClick={() => setOpen(true)}
      >
        Delete my account
      </PillButton>
      {open && (
        <Suspense fallback={null}>
          <DeleteAccountDialog onClose={() => setOpen(false)} />
        </Suspense>
      )}
    </section>
  );
}

type Load =
  { phase: "loading" } | { phase: "error"; message: string } | { phase: "ready"; page: SavedPage };

/** The three categories the shopper searched most, from the searches loaded: their own data, counted here. */
function topCategories(items: SavedPage["items"]) {
  const counts = new Map<string, number>();
  for (const item of items) {
    const label = item.category ? keyInWords(item.category) : "Other";
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  const top = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3);
  /* v8 ignore next -- unreachable: this runs only with 2 or more items, so top[0] exists */
  const most = top[0]?.[1] ?? 1;
  return top.map(([label, count]) => ({ label, count, share: count / most }));
}

function SearchesCard({ userId }: { userId: string }) {
  const [load, setLoad] = useState<Load>({ phase: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    setLoad({ phase: "loading" });
    getAccountService()
      .searches(null)
      .then(
        (page) => live && setLoad({ phase: "ready", page }),
        (e: unknown) => {
          if (!live) return;
          if (e instanceof AccountError && e.kind === "signedOut")
            void getAuthService().dropSession(); // the page then asks the shopper to sign in again
          setLoad({
            phase: "error",
            message: e instanceof AccountError ? e.message : ACCOUNT_MESSAGES.unknown,
          });
        },
      );
    return () => {
      live = false;
    };
  }, [userId, attempt]);

  const count =
    load.phase === "ready"
      ? `${load.page.items.length}${load.page.nextCursor ? "+" : ""}`
      : load.phase === "loading"
        ? "…"
        : "–";
  const latest = load.phase === "ready" ? load.page.items[0] : undefined;

  return (
    <section
      aria-labelledby="searches-title"
      className="relative overflow-hidden rounded-xl border border-border bg-card p-5 text-foreground shadow-[var(--shadow-lift)] sm:p-7"
    >
      <div className="relative">
        <div className="flex items-center gap-3">
          <span className="grid h-10 w-10 place-items-center rounded-lg bg-primary-soft text-primary-soft-foreground">
            <Search className="h-5 w-5" aria-hidden />
          </span>
          <h2 id="searches-title" className="font-serif text-2xl text-foreground">
            Your searches
          </h2>
        </div>
        <p className="mt-6 flex items-baseline gap-3">
          <span
            className="tick-figure font-serif text-7xl leading-none tracking-[-0.02em] text-foreground"
            aria-live="polite"
          >
            {count}
          </span>
          <span className="text-muted-foreground">
            saved {count === "1" ? "search" : "searches"}
          </span>
        </p>
        {load.phase === "error" && (
          <div
            role="alert"
            className="mt-4 flex flex-wrap items-center gap-3 text-sm text-muted-foreground"
          >
            {load.message}
            <button
              type="button"
              onClick={() => setAttempt((n) => n + 1)}
              className={pillButton({ variant: "outline", size: "sm" })}
            >
              Try again
            </button>
          </div>
        )}
        {latest && (
          <div className="mt-6 border-t border-border pt-5">
            <p className="eyebrow flex items-center gap-1.5">
              <Clock className="h-3.5 w-3.5" aria-hidden /> Latest
            </p>
            <p className="mt-2 line-clamp-2 text-foreground">{latest.request}</p>
            <p className="mt-1 text-sm text-muted-foreground">Saved {savedAt(latest.createdAt)}</p>
          </div>
        )}
        {load.phase === "ready" && load.page.items.length > 1 && (
          <div className="mt-6 border-t border-border pt-5">
            <p className="eyebrow">
              {load.page.nextCursor
                ? `Most searched, in your latest ${load.page.items.length}`
                : "What you research most"}
            </p>
            <ul className="mt-4 space-y-3">
              {topCategories(load.page.items).map(({ label, share, count }) => (
                <li key={label} className="text-sm">
                  <div className="flex justify-between text-muted-foreground">
                    <span className="text-foreground">{label}</span>
                    <span className="font-mono">{count}</span>
                  </div>
                  <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-secondary">
                    <div
                      className="h-full rounded-full bg-primary"
                      style={{ width: `${Math.round(share * 100)}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="mt-7 flex flex-wrap gap-3 border-t border-border pt-6">
          <Link to="/my-searches" className={pillButton({ size: "md" })}>
            Open My searches <ArrowRight className="h-4 w-4" aria-hidden />
          </Link>
          <Link to="/research" className={pillButton({ variant: "outline", size: "md" })}>
            Start a search
          </Link>
        </div>
      </div>
    </section>
  );
}
