import { Link } from "@tanstack/react-router";
import { useCallback, useEffect, useRef } from "react";
import { Menu, X } from "lucide-react";
import { BrandMark } from "./ui";
import { pillButton } from "./pill-button";
import { ThemeToggle } from "./ThemeToggle";
import { AccountControls, SignInError } from "./AccountControls";
import { useAuth } from "@/lib/auth/service";
import { cn } from "@/lib/utils";

const links = [
  { to: "/", label: "Home" },
  { to: "/research", label: "Research" },
] as const;

/** Shown only to a signed-in shopper (US-30). */
const myLink = { to: "/my-searches", label: "My searches" } as const;

const linkCls =
  "inline-flex min-h-11 items-center rounded-lg px-2.5 text-[13.5px] font-medium transition-colors hover:text-foreground";
/** The page open now is dark on a grey pill, and the others grey: never shown by colour alone. */
const activeCls = "bg-secondary text-foreground";
const inactiveCls = "text-muted-foreground";

export function Navbar({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const menuButton = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const auth = useAuth().status;
  const signedIn = auth === "signedIn";
  const shown = signedIn ? [...links, myLink] : links;

  // Closing gives focus back to the menu button, so it never drops to the page body.
  const close = useCallback(() => {
    onOpenChange(false);
    menuButton.current?.focus();
  }, [onOpenChange]);

  // While the small-screen menu is open, focus stays in it: the close button, then the panel's links.
  useEffect(() => {
    if (!open) return;
    const stops = (): HTMLElement[] =>
      [
        menuButton.current,
        /* v8 ignore start -- unreachable: the menu panel is gone only between drawing the closed menu and removing this listener */
        ...(panel.current?.querySelectorAll<HTMLElement>("a, button") ?? []),
        /* v8 ignore stop */
      ].filter((el) => el !== null);
    stops()[1]?.focus();

    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") close();
      if (e.key !== "Tab") return;
      e.preventDefault();
      const all = stops();
      const at = all.indexOf(document.activeElement as HTMLElement);
      all[(at + (e.shiftKey ? -1 : 1) + all.length) % all.length]?.focus();
    }
    // The menu exists only below the md breakpoint: if the screen grows, close it, or the page stays inert.
    const wide = window.matchMedia("(min-width: 48rem)");
    function onWidth() {
      if (wide.matches) onOpenChange(false);
    }
    document.addEventListener("keydown", onKey);
    wide.addEventListener("change", onWidth);
    return () => {
      document.removeEventListener("keydown", onKey);
      wide.removeEventListener("change", onWidth);
    };
  }, [open, close, onOpenChange]);

  return (
    <header className="sticky top-0 z-50 border-b border-border bg-surface">
      <nav
        className="mx-auto flex h-[4.25rem] max-w-[81.25rem] items-center justify-between gap-6 px-5 md:px-8 lg:px-10"
        aria-label="Main"
      >
        <div inert={open} className="flex items-center gap-8">
          <BrandMark />
        </div>
        <ul className="hidden flex-1 items-center gap-1 md:flex">
          {shown.map((l) => (
            <li key={l.to}>
              <Link
                to={l.to}
                className={linkCls}
                activeProps={{ className: activeCls }}
                inactiveProps={{ className: inactiveCls }}
                activeOptions={{ exact: true }}
              >
                {l.label}
              </Link>
            </li>
          ))}
          {/* Sign-in sits with the links, pushed to the right, so the buttons keep their place (US-30). */}
          {auth !== "unavailable" && (
            <li className="ml-auto">
              <AccountControls layout="bar" />
            </li>
          )}
        </ul>
        <div className="hidden items-center gap-2 md:flex">
          <ThemeToggle />
          <Link to="/research" className={pillButton({ size: "sm" })}>
            Get started
          </Link>
        </div>
        <div className="flex items-center md:hidden">
          <div inert={open}>
            <ThemeToggle />
          </div>
          <button
            ref={menuButton}
            className="grid h-11 w-11 place-items-center rounded-lg hover:bg-secondary md:hidden"
            onClick={() => (open ? close() : onOpenChange(true))}
            aria-label={open ? "Close menu" : "Open menu"}
            aria-expanded={open}
          >
            {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </nav>
      {open && (
        <div
          ref={panel}
          className="animate-menu max-h-[calc(100dvh-4.25rem)] overflow-y-auto border-t border-border bg-popover px-5 pb-5 pt-2 shadow-[var(--shadow-float)] md:hidden"
        >
          {links.map((l) => (
            <Link
              key={l.to}
              to={l.to}
              onClick={close}
              className={cn(linkCls, "flex min-h-12 border-b border-border text-[15px]")}
              activeProps={{ className: activeCls }}
              inactiveProps={{ className: inactiveCls }}
              activeOptions={{ exact: true }}
            >
              {l.label}
            </Link>
          ))}
          <div className="mt-4 flex flex-wrap gap-2">
            <AccountControls layout="panel" onNavigate={close} />
            <Link
              to="/research"
              onClick={close}
              className={cn(pillButton({ size: "sm" }), "flex-1")}
            >
              Get started
            </Link>
          </div>
        </div>
      )}
      <SignInError />
    </header>
  );
}
