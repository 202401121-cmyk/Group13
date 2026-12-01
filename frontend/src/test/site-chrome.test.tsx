/**
 * The frame round every page (US-30): the navigation with its small-screen menu, the footer, the theme switch and
 * the shared pieces (brand mark, page hero, headings, buttons, the lost page, the illustrations and the toaster).
 * Rendered with React itself; the router, sign-in and account services are stand-ins.
 */
import { act, createRef, type ReactElement, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";
import { Navbar } from "@/components/shopsense/Navbar";
import { Footer } from "@/components/shopsense/Footer";
import { ThemeToggle } from "@/components/shopsense/ThemeToggle";
import { PageShell } from "@/components/shopsense/PageShell";
import { PageHero } from "@/components/shopsense/PageHero";
import { LostPage } from "@/components/shopsense/LostPage";
import { ResearchPipeline } from "@/components/shopsense/ResearchPipeline";
import { EvidenceGraph } from "@/components/shopsense/EvidenceGraph";
import { Badge, BrandMark, Card, PillButton, SectionHeading } from "@/components/shopsense/ui";
import { Button } from "@/components/ui/button";
import { Toaster } from "@/components/ui/sonner";
import { setAccountServiceForTests } from "@/lib/account/service";
import { AccountError } from "@/lib/account/types";
import { setAuthServiceForTests } from "@/lib/auth/service";
import { SIGN_IN_FAILED, type AuthService, type AuthState } from "@/lib/auth/types";

vi.mock("@tanstack/react-router", () => ({
  Link: ({
    to,
    hash,
    search,
    children,
    className,
    onClick,
    "aria-label": label,
  }: {
    to: string;
    hash?: string;
    search?: Record<string, string>;
    children: ReactNode;
    className?: string;
    onClick?: () => void;
    "aria-label"?: string;
  }) => (
    <a
      href={`${to}${search ? `?${new URLSearchParams(search).toString()}` : ""}${hash ? `#${hash}` : ""}`}
      className={className}
      aria-label={label}
      onClick={(e) => {
        e.preventDefault(); // no page to go to in the test
        onClick?.();
      }}
    >
      {children}
    </a>
  ),
  useRouterState: ({ select }: { select: (s: { location: { href: string } }) => string }) =>
    select({ location: { href: "/features" } }),
}));

let root: Root | null = null;
let host: HTMLElement;
const originalMatchMedia = window.matchMedia;

beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
  document.documentElement.classList.remove("dark");
  window.matchMedia = originalMatchMedia;
  setAuthServiceForTests(null);
  setAccountServiceForTests(null);
  vi.restoreAllMocks();
  vi.useRealTimers();
});

async function render(element: ReactElement) {
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  await act(async () => root!.render(element));
  await act(async () => new Promise((resolve) => setTimeout(resolve, 0))); // the profile's name
  return host;
}

function fakeAuth(state: AuthState) {
  const auth = {
    isMock: true,
    current: () => state,
    subscribe: () => () => undefined,
    start: () => undefined,
    signIn: vi.fn(async () => undefined),
    signOut: vi.fn(async () => undefined),
    accessToken: async () => null,
    refreshedToken: async () => null,
    dropSession: vi.fn(async () => undefined),
  } satisfies AuthService;
  setAuthServiceForTests(auth);
  setAccountServiceForTests({
    isMock: true,
    me: async () => ({ signedIn: true, displayName: null }),
    searches: async () => ({ items: [], nextCursor: null }),
    search: async () => {
      throw new AccountError("notFound");
    },
  });
  return auth;
}

let userCount = 0;
function signedIn(): AuthState {
  userCount += 1;
  return { status: "signedIn", user: { id: `chrome-${userCount}`, name: "Asha Rao" } };
}

function links(within: Element): string[] {
  return [...within.querySelectorAll("a")].map((a) => (a.textContent ?? "").trim());
}

function link(within: Element, name: string): HTMLAnchorElement | undefined {
  return [...within.querySelectorAll("a")].find((a) => (a.textContent ?? "").trim() === name);
}

function labelled(label: string): HTMLButtonElement | null {
  return document.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
}

function key(name: string, shiftKey = false) {
  act(() => {
    document.dispatchEvent(new KeyboardEvent("keydown", { key: name, shiftKey, bubbles: true }));
  });
}

/** A screen-width query the test can widen, with its change listeners. */
function controllableWidth() {
  const listeners = new Set<() => void>();
  const wide = { matches: false };
  window.matchMedia = ((query: string) => {
    if (query !== "(min-width: 48rem)") return originalMatchMedia(query);
    return {
      get matches() {
        return wide.matches;
      },
      media: query,
      addEventListener: (_: string, l: () => void) => listeners.add(l),
      removeEventListener: (_: string, l: () => void) => listeners.delete(l),
    };
  }) as unknown as typeof window.matchMedia;
  return {
    listeners,
    widen(to: boolean, inAct = true) {
      wide.matches = to;
      if (inAct) act(() => listeners.forEach((l) => l()));
      else listeners.forEach((l) => l());
    },
  };
}

describe("the navigation", () => {
  it("shows a guest Home, Research, Sign in and Get started, and the closed menu button", async () => {
    fakeAuth({ status: "guest" });
    await render(<Navbar open={false} onOpenChange={() => undefined} />);
    const nav = host.querySelector('nav[aria-label="Main"]')!;
    const bar = nav.querySelector("ul")!;
    expect(links(bar)).toEqual(["Home", "Research", "Sign in"]);
    expect(link(bar, "Sign in")?.getAttribute("href")).toBe("/sign-in?next=%2Ffeatures");
    expect(link(nav, "Get started")?.getAttribute("href")).toBe("/research");
    expect(nav.querySelector('a[aria-label="ShopSense home"]')?.getAttribute("href")).toBe("/");
    const menu = labelled("Open menu")!;
    expect(menu.getAttribute("aria-expanded")).toBe("false");
    expect(labelled("Close menu")).toBeNull();
  });

  it("adds My searches for a signed-in shopper", async () => {
    fakeAuth(signedIn());
    await render(<Navbar open={false} onOpenChange={() => undefined} />);
    const bar = host.querySelector('nav[aria-label="Main"] ul')!;
    expect(links(bar)).toEqual(["Home", "Research", "My searches"]);
    expect(link(bar, "My searches")?.getAttribute("href")).toBe("/my-searches");
    expect(bar.querySelector('button[aria-label="Asha Rao, account menu"]')).not.toBeNull();
  });

  it("has no account control where sign-in isn't set up", async () => {
    fakeAuth({ status: "unavailable" });
    await render(<Navbar open={false} onOpenChange={() => undefined} />);
    const bar = host.querySelector('nav[aria-label="Main"] ul')!;
    expect(bar.querySelectorAll("li")).toHaveLength(2);
    expect(links(bar)).toEqual(["Home", "Research"]);
  });

  it("says why a sign-in failed under the bar", async () => {
    fakeAuth({ status: "guest", error: SIGN_IN_FAILED });
    await render(<Navbar open={false} onOpenChange={() => undefined} />);
    expect(host.querySelector('[role="alert"]')?.textContent).toContain(SIGN_IN_FAILED);
  });

  it("the menu button asks to open the menu", async () => {
    fakeAuth({ status: "guest" });
    const onOpenChange = vi.fn();
    await render(<Navbar open={false} onOpenChange={onOpenChange} />);
    act(() => labelled("Open menu")!.click());
    expect(onOpenChange).toHaveBeenCalledWith(true);
  });
});

describe("the small-screen menu", () => {
  it("opens with focus on its first link, makes the page behind inert, and the button closes it", async () => {
    fakeAuth({ status: "guest" });
    await render(
      <PageShell>
        <h1>Features</h1>
      </PageShell>,
    );
    const main = host.querySelector("main")!;
    expect(main.textContent).toBe("Features");
    expect(main.hasAttribute("inert")).toBe(false);

    act(() => labelled("Open menu")!.click());
    const close = labelled("Close menu")!;
    expect(close.getAttribute("aria-expanded")).toBe("true");
    const panel = host.querySelector("header > div.animate-menu")!;
    expect(links(panel)).toEqual(["Home", "Research", "Sign in", "Get started"]);
    expect(document.activeElement).toBe(link(panel, "Home"));
    expect(main.hasAttribute("inert")).toBe(true);
    expect(host.querySelector("footer")!.parentElement!.hasAttribute("inert")).toBe(true);

    act(() => close.click());
    expect(host.querySelector("header > div.animate-menu")).toBeNull();
    expect(document.activeElement).toBe(labelled("Open menu"));
    expect(main.hasAttribute("inert")).toBe(false);
  });

  it("keeps Tab and Shift+Tab inside the menu, wrapping round to the close button", async () => {
    fakeAuth({ status: "guest" });
    await render(
      <PageShell>
        <p>Page</p>
      </PageShell>,
    );
    act(() => labelled("Open menu")!.click());
    const panel = host.querySelector("header > div.animate-menu")!;
    const close = labelled("Close menu")!;

    key("Tab");
    expect(document.activeElement).toBe(link(panel, "Research"));
    key("Tab", true);
    key("Tab", true);
    expect(document.activeElement).toBe(close);
    key("Tab", true); // from the close button back round to the last link
    expect(document.activeElement).toBe(link(panel, "Get started"));
    key("Tab");
    expect(document.activeElement).toBe(close);
    key("a"); // any other key changes nothing
    expect(document.activeElement).toBe(close);
    expect(host.querySelector("header > div.animate-menu")).not.toBeNull();
  });

  it("closes with Escape and gives focus back to the menu button", async () => {
    fakeAuth({ status: "guest" });
    await render(
      <PageShell>
        <p>Page</p>
      </PageShell>,
    );
    act(() => labelled("Open menu")!.click());
    key("Escape");
    expect(host.querySelector("header > div.animate-menu")).toBeNull();
    expect(document.activeElement).toBe(labelled("Open menu"));
  });

  it("closes when one of its links or the shopper's own places is chosen", async () => {
    fakeAuth(signedIn());
    await render(
      <PageShell>
        <p>Page</p>
      </PageShell>,
    );
    act(() => labelled("Open menu")!.click());
    let panel = host.querySelector("header > div.animate-menu")!;
    expect(links(panel)).toEqual([
      "Home",
      "Research",
      "My searches",
      "Your profile",
      "Get started",
    ]);
    act(() => link(panel, "Research")!.click());
    expect(host.querySelector("header > div.animate-menu")).toBeNull();

    act(() => labelled("Open menu")!.click());
    panel = host.querySelector("header > div.animate-menu")!;
    act(() => link(panel, "Your profile")!.click());
    expect(host.querySelector("header > div.animate-menu")).toBeNull();

    act(() => labelled("Open menu")!.click());
    panel = host.querySelector("header > div.animate-menu")!;
    act(() => link(panel, "Get started")!.click());
    expect(host.querySelector("header > div.animate-menu")).toBeNull();
    expect(document.activeElement).toBe(labelled("Open menu"));
  });

  it("closes when the screen grows past the small-screen width, and stops listening once closed", async () => {
    fakeAuth({ status: "guest" });
    const width = controllableWidth();
    await render(
      <PageShell>
        <p>Page</p>
      </PageShell>,
    );
    act(() => labelled("Open menu")!.click());
    expect(width.listeners.size).toBe(1);
    width.widen(false); // still small: stays open
    expect(host.querySelector("header > div.animate-menu")).not.toBeNull();
    width.widen(true);
    expect(host.querySelector("header > div.animate-menu")).toBeNull();
    expect(width.listeners.size).toBe(0);
    key("Escape"); // no longer listened for
    expect(labelled("Open menu")).not.toBeNull();
  });
});

describe("the footer", () => {
  it("lists every group for a guest, with How It Works on the home page, and this year", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2031-05-01T00:00:00Z"));
    fakeAuth({ status: "guest" });
    await render(<Footer />);
    const nav = host.querySelector('nav[aria-label="Footer"]')!;
    expect([...nav.querySelectorAll("h2")].map((h) => h.textContent)).toEqual([
      "Product",
      "Account",
      "Company",
    ]);
    expect(links(nav)).toEqual([
      "Home",
      "How It Works",
      "Research",
      "Features",
      "Sign in",
      "My searches",
      "Your profile",
      "About",
      "Contact",
      "FAQ",
      "Privacy Policy",
    ]);
    expect(link(nav, "How It Works")?.getAttribute("href")).toBe("/#how");
    expect(link(nav, "Home")?.getAttribute("href")).toBe("/");
    expect(host.textContent).toContain("© 2031 ShopSense. All rights reserved.");
    expect(host.textContent).toContain("A student project by IT314 Group 13");
  });

  it("has no Sign in for a signed-in shopper", async () => {
    fakeAuth(signedIn());
    await render(<Footer />);
    const nav = host.querySelector('nav[aria-label="Footer"]')!;
    expect(links(nav)).toContain("My searches");
    expect(links(nav)).not.toContain("Sign in");
  });

  it("has no Account group where sign-in isn't set up", async () => {
    fakeAuth({ status: "unavailable" });
    await render(<Footer />);
    const nav = host.querySelector('nav[aria-label="Footer"]')!;
    expect([...nav.querySelectorAll("h2")].map((h) => h.textContent)).toEqual([
      "Product",
      "Company",
    ]);
    expect(links(nav)).not.toContain("Your profile");
  });
});

describe("the theme switch", () => {
  it("starts from the page's theme, switches it and remembers the choice", async () => {
    const stored = vi.spyOn(Storage.prototype, "setItem");
    await render(<ThemeToggle />);
    const toDark = labelled("Switch to dark mode")!;
    expect(toDark.getAttribute("aria-pressed")).toBe("false");

    act(() => toDark.click());
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(stored).toHaveBeenLastCalledWith("shopsense.theme", "dark");
    const toLight = labelled("Switch to light mode")!;
    expect(toLight.getAttribute("aria-pressed")).toBe("true");

    act(() => toLight.click());
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(stored).toHaveBeenLastCalledWith("shopsense.theme", "light");
  });

  it("reads a dark page as dark", async () => {
    document.documentElement.classList.add("dark");
    await render(<ThemeToggle />);
    expect(labelled("Switch to light mode")?.getAttribute("aria-pressed")).toBe("true");
  });

  it("still switches when the browser refuses to store the choice", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("storage is off");
    });
    await render(<ThemeToggle />);
    act(() => labelled("Switch to dark mode")!.click());
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(labelled("Switch to light mode")).not.toBeNull();
  });
});

describe("the shared page pieces", () => {
  it("the page hero has its eyebrow, one heading, the lead and anything added", async () => {
    await render(
      <PageHero eyebrow="About" title="Why ShopSense" lead="Plain facts, each with its source.">
        <a href="/research">Start</a>
      </PageHero>,
    );
    expect(host.querySelector("p")?.textContent).toBe("About");
    expect(host.querySelectorAll("h1")).toHaveLength(1);
    expect(host.querySelector("h1")?.textContent).toBe("Why ShopSense");
    expect(host.textContent).toContain("Plain facts, each with its source.");
    expect(links(host)).toEqual(["Start"]);
  });

  it("a section heading shows its eyebrow and description only when given", async () => {
    await render(
      <>
        <SectionHeading
          eyebrow="HOW IT WORKS"
          title="Five steps"
          description="From brief to pick."
        />
        <SectionHeading title="Bare" />
      </>,
    );
    const [full, bare] = [...host.children];
    expect([...full!.querySelectorAll("p")].map((p) => p.textContent)).toEqual([
      "HOW IT WORKS",
      "From brief to pick.",
    ]);
    expect(full!.querySelector("h2")?.textContent).toBe("Five steps");
    expect(bare!.querySelectorAll("p")).toHaveLength(0);
    expect(bare!.querySelector("h2")?.textContent).toBe("Bare");
  });

  it("a pill button, badge and card keep their content, extra classes and button props", async () => {
    const onClick = vi.fn();
    await render(
      <>
        <PillButton variant="outline" size="sm" className="extra" type="submit" onClick={onClick}>
          Go
        </PillButton>
        <Badge>NEW</Badge>
        <Card className="wide">Inside</Card>
      </>,
    );
    const pill = host.querySelector("button")!;
    expect(pill.getAttribute("type")).toBe("submit");
    expect(pill.className).toContain("extra");
    act(() => pill.click());
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(host.querySelector("span")?.textContent).toBe("NEW");
    const card = [...host.querySelectorAll("div")].find((d) => d.textContent === "Inside")!;
    expect(card.className).toContain("wide");
    expect(card.className).toContain("rounded-2xl");
  });

  it("the brand mark links home with its name", async () => {
    await render(<BrandMark />);
    const home = host.querySelector("a")!;
    expect(home.getAttribute("href")).toBe("/");
    expect(home.getAttribute("aria-label")).toBe("ShopSense home");
    expect(home.textContent).toBe("ShopSense");
  });

  it("the lost page has one heading, the words and the way on, with the brand mark", async () => {
    await render(
      <LostPage
        title="We couldn't find that page"
        text="The address may be old."
        actions={<a href="/">Go home</a>}
      />,
    );
    expect(host.querySelectorAll("h1")).toHaveLength(1);
    expect(host.querySelector("h1")?.textContent).toBe("We couldn't find that page");
    expect(host.querySelector("main")?.textContent).toContain("The address may be old.");
    expect(links(host)).toEqual(["ShopSense", "Go home"]);
    expect(host.querySelector("[data-motion-loop]")?.getAttribute("aria-hidden")).toBe("true");
    expect(host.querySelectorAll("rect")).toHaveLength(4);
  });

  it("the workflow illustration names its five stages and says it isn't live", async () => {
    await render(<ResearchPipeline />);
    expect(host.textContent).toContain("Workflow illustration · Not live research");
    const list = host.querySelector('ol[aria-label="ShopSense workflow illustration"]')!;
    expect([...list.querySelectorAll("li")].map((li) => li.textContent)).toEqual([
      "Intake",
      "Research",
      "Verify",
      "Match",
      "Decide",
    ]);
  });

  it("the evidence picture is one labelled image, with the rupee sign set apart in its mono text", async () => {
    await render(<EvidenceGraph className="hero-graph" />);
    const picture = host.querySelector('[role="img"]')!;
    expect(picture.getAttribute("aria-label")).toBe(
      "An illustration: four sources linked to the product they made the best match",
    );
    expect(picture.className).toContain("hero-graph");
    expect(picture.textContent).toContain("Reddit thread18 owners agree");
    expect(picture.textContent).toContain("Store listing₹68,990 today");
    const rupee = [...picture.querySelectorAll("span.font-sans")];
    expect(rupee.map((s) => s.textContent)).toEqual(["₹"]);
    expect(rupee[0]!.parentElement?.textContent).toBe("₹68,990 today");
    expect(picture.textContent).toContain("Nova Book 14");
    expect(picture.textContent).toContain("Every value linked to its source");
    expect(picture.querySelectorAll(".bar-fill")).toHaveLength(3);
  });

  it("a button is a plain button by default, or styles its child instead", async () => {
    const ref = createRef<HTMLButtonElement>();
    await render(
      <>
        <Button ref={ref} className="mine">
          Save
        </Button>
        <Button asChild variant="link" size="sm">
          <a href="/faq">FAQ</a>
        </Button>
      </>,
    );
    const plain = host.querySelector("button")!;
    expect(ref.current).toBe(plain);
    expect(plain.textContent).toBe("Save");
    expect(plain.className).toContain("mine");
    expect(plain.className).toContain("bg-primary");
    const child = host.querySelector("a")!;
    expect(host.querySelectorAll("button")).toHaveLength(1);
    expect(child.getAttribute("href")).toBe("/faq");
    expect(child.className).toContain("underline-offset-4");
    expect(Button.displayName).toBe("Button");
  });

  it("the toaster shows a toast with the app's styling", async () => {
    await render(<Toaster position="bottom-center" />);
    await act(async () => {
      toast("Your brief was saved");
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    const shown = host.querySelector("[data-sonner-toast]");
    expect(shown?.textContent).toContain("Your brief was saved");
    expect(shown?.className).toContain("toast");
    expect(host.querySelector("[data-sonner-toaster]")?.className).toContain("toaster");
  });
});
