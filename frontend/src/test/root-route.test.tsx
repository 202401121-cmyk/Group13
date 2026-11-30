/**
 * The app's root route (__root.tsx), in a real router kept in memory (US-32): the head every page shares, the page
 * for an address that leads nowhere, the page for one that failed to load (and its "Try again"), the shell around
 * every page, and the toasts, which load only on a search's results page.
 */
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  type ErrorRouteComponent,
  type NotFoundRouteComponent,
  type RouteComponent,
} from "@tanstack/react-router";
import { act, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Route as RootRoute } from "@/routes/__root";
import { Route as AboutRoute } from "@/routes/about";
import {
  click,
  getByRole,
  hasText,
  queryByRole,
  renderPage,
  settle,
  unmountPage,
} from "./helpers/memoryRouter";

afterEach(() => {
  unmountPage();
  vi.restoreAllMocks();
  localStorage.clear();
  document.documentElement.classList.remove("dark");
});

type Tag = { title?: string; name?: string; content?: string; rel?: string; href?: string };
const head = () => (RootRoute.options.head as () => { meta: Tag[]; links: Tag[] })();
type RootOptions = typeof RootRoute.options & {
  shellComponent: (props: { children: ReactNode }) => ReactNode;
};
const options = RootRoute.options as RootOptions;
const NotFound = options.notFoundComponent as NotFoundRouteComponent;
const ErrorPage = options.errorComponent as ErrorRouteComponent;
const RootComponent = options.component as RouteComponent;
const Shell = options.shellComponent;
type HeadFn = NonNullable<NonNullable<Parameters<typeof createRootRoute>[0]>["head"]>;
const sharedHead = options.head as unknown as () => Awaited<ReturnType<HeadFn>>;

describe("the head every page shares", () => {
  it("names the app, fits the screen, and loads the stylesheet, the fonts and the icon", () => {
    const { meta, links } = head();
    expect(meta).toContainEqual({ title: "ShopSense" });
    expect(meta).toContainEqual({
      name: "viewport",
      content: "width=device-width, initial-scale=1",
    });
    expect(links.filter((l) => l.rel === "stylesheet").length).toBeGreaterThan(0);
    expect(links).toContainEqual({ rel: "icon", href: "/favicon.ico", type: "image/x-icon" });
  });
});

describe("an address that leads nowhere", () => {
  it("says the page can't be found, and offers home and a new search", async () => {
    await renderPage(AboutRoute, {
      path: "/about",
      url: "/no-such-page",
      notFoundComponent: NotFound,
      noOtherPages: true,
    });
    expect(getByRole("heading", "We can't find that page")).toBeTruthy();
    expect(hasText("It may have moved, or the address may be wrong.")).toBe(true);
    expect(getByRole("link", "Go home").getAttribute("href")).toBe("/");
    expect(getByRole("link", "Start a search").getAttribute("href")).toBe("/research");
  });
});

describe("a page that fails to load", () => {
  function flakyPage() {
    let fail = true;
    const route = createRootRoute({
      component: () => {
        if (fail) throw new Error("the page broke");
        return <h1>The page, working</h1>;
      },
    });
    return { route, mend: () => (fail = false) };
  }

  it("says so in plain words, logs the error, and offers home", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    const { route } = flakyPage();
    await renderPage(route, { path: "/broken", url: "/broken", errorComponent: ErrorPage });
    expect(getByRole("heading", "This page didn't load")).toBeTruthy();
    expect(hasText("Something went wrong on our end. You can try again, or head back home.")).toBe(
      true,
    );
    expect(getByRole("link", "Go home").getAttribute("href")).toBe("/");
    expect(logged).toHaveBeenCalledWith(expect.objectContaining({ message: "the page broke" }));
  });

  it("Try again reloads the page's data and draws it again", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { route, mend } = flakyPage();
    const { router } = await renderPage(route, {
      path: "/broken",
      url: "/broken",
      errorComponent: ErrorPage,
    });
    const invalidate = vi.spyOn(router, "invalidate");
    mend();
    await click(getByRole("button", "Try again"));
    expect(invalidate).toHaveBeenCalled();
    expect(getByRole("heading", "The page, working")).toBeTruthy();
    expect(queryByRole("heading", "This page didn't load")).toBeNull();
  });
});

describe("the shell around every page", () => {
  /** Draws the app's shell as the whole document, as the server does, around a page. */
  async function openShell() {
    const root = createRootRoute({
      head: () => sharedHead(),
      shellComponent: Shell,
      component: () => <h1>A page</h1>,
    });
    const router = createRouter({
      routeTree: root,
      history: createMemoryHistory({ initialEntries: ["/"] }),
    });
    await act(async () => {
      await router.load();
    });
    const app = createRoot(document);
    await act(async () => app.render(<RouterProvider router={router} />));
    await settle();
    const shell = {
      lang: document.documentElement.getAttribute("lang"),
      title: document.title,
      icon: document.head.querySelector("link[rel=icon]")?.getAttribute("href"),
      page: document.body.querySelector("h1")?.textContent,
      script: document.head.querySelector("script")?.textContent ?? "",
    };
    act(() => app.unmount());
    document.documentElement.innerHTML = "<head></head><body></body>";
    return shell;
  }

  it("is an English document with the shared head, the theme script and the page inside", async () => {
    const shell = await openShell();
    expect(shell.lang).toBe("en");
    expect(shell.title).toBe("ShopSense");
    expect(shell.icon).toBe("/favicon.ico");
    expect(shell.page).toBe("A page");
    expect(shell.script).toContain('localStorage.getItem("shopsense.theme")');
  });

  it("its theme script turns on dark mode when the shopper chose it", async () => {
    const { script } = await openShell();
    localStorage.setItem("shopsense.theme", "dark");
    new Function(script)();
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });

  it("its theme script keeps the light theme the shopper chose, even when the system prefers dark", async () => {
    const { script } = await openShell();
    const prefersDark = vi
      .spyOn(window, "matchMedia")
      .mockReturnValue({ matches: true } as unknown as MediaQueryList);
    try {
      localStorage.setItem("shopsense.theme", "light");
      new Function(script)();
      expect(document.documentElement.classList.contains("dark")).toBe(false);
    } finally {
      prefersDark.mockRestore();
    }
  });

  it("its theme script follows the system's dark setting when the shopper chose nothing", async () => {
    const { script } = await openShell();
    const prefersDark = vi
      .spyOn(window, "matchMedia")
      .mockReturnValue({ matches: true } as unknown as MediaQueryList);
    try {
      localStorage.removeItem("shopsense.theme");
      new Function(script)();
      expect(document.documentElement.classList.contains("dark")).toBe(true);
    } finally {
      prefersDark.mockRestore();
    }
  });
});

describe("the toasts", () => {
  async function openApp(url: string) {
    const root = createRootRoute({ component: RootComponent });
    const page = createRoute({
      getParentRoute: () => root,
      path: "$",
      component: () => <h1>A page</h1>,
    });
    const history = createMemoryHistory({ initialEntries: [url] });
    const router = createRouter({ routeTree: root.addChildren([page]), history });
    await act(async () => {
      await router.load();
    });
    const host = document.body.appendChild(document.createElement("div"));
    const app = createRoot(host);
    await act(async () => app.render(<RouterProvider router={router} />));
    await settle(10);
    return { router, done: () => act(() => app.unmount()) };
  }
  const toaster = () => document.querySelector("section[aria-label^='Notifications']");

  it("aren't loaded on other pages, which still draw inside the root", async () => {
    const { done } = await openApp("/research");
    expect(getByRole("heading", "A page")).toBeTruthy();
    expect(toaster()).toBeNull();
    done();
  });

  it("load on a search's results page, and stay after the shopper leaves it", async () => {
    const { router, done } = await openApp("/s/sess_0123456789abcdef01234567/results");
    await vi.waitFor(() => expect(toaster()).not.toBeNull(), { timeout: 10_000 });
    await act(async () => {
      await router.navigate({ to: "/about" as string });
    });
    await settle();
    expect(router.state.location.pathname).toBe("/about");
    expect(toaster()).not.toBeNull();
    done();
  });
});
