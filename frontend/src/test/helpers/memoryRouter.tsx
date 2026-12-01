/**
 * Renders one route module's own page inside a real TanStack router kept in memory (US-32). The page sits at its
 * real path, and every other address lands on a stand-in page that shows where the app went, so a test can follow a
 * link or a navigation without the app's root shell, its stylesheets or any network.
 *
 * Drawn with React itself (createRoot and act), as the other page tests do; the queries below find elements by
 * their role and accessible text.
 */
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  type AnyRoute,
  type ErrorRouteComponent,
  type NotFoundRouteComponent,
  type RouteComponent,
} from "@tanstack/react-router";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { vi } from "vitest";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

export interface PageOptions {
  /** The page's own path pattern, such as "/s/$sessionId/questions". */
  path: string;
  /** The address the test opens. */
  url: string;
  /** History state the page is opened with (what a Link's `state` would carry). */
  state?: Record<string, unknown>;
  /** What the root shows when the page throws. */
  errorComponent?: ErrorRouteComponent;
  /** What the root shows for an address no route matches. */
  notFoundComponent?: NotFoundRouteComponent;
  /** Leave out the stand-in page, so an unknown address is not found. */
  noOtherPages?: boolean;
}

let mounted: Root | null = null;

/** Opens `url` in a fresh memory router whose `path` route draws `route`'s own component. */
export async function renderPage(route: AnyRoute, options: PageOptions) {
  const root = createRootRoute({
    component: Outlet,
    ...(options.errorComponent ? { errorComponent: options.errorComponent } : {}),
    ...(options.notFoundComponent ? { notFoundComponent: options.notFoundComponent } : {}),
  });
  const page = createRoute({
    getParentRoute: () => root,
    path: options.path,
    component: route.options.component as RouteComponent,
  });
  // The stand-in for every page but the one under test: it names the address it was opened at.
  const others = createRoute({
    getParentRoute: () => root,
    path: "$",
    component: () => <p data-testid="elsewhere">{router.state.location.pathname}</p>,
  });
  const history = createMemoryHistory({ initialEntries: [options.url] });
  if (options.state) history.replace(options.url, options.state);
  const router = createRouter({
    routeTree: root.addChildren(options.noOtherPages ? [page] : [page, others]),
    history,
  });
  await act(async () => {
    await router.load();
  });
  const host = document.body.appendChild(document.createElement("div"));
  mounted = createRoot(host);
  await act(async () => mounted!.render(<RouterProvider router={router} />));
  await settle();
  return { router, history, host };
}

/** Unmounts the page and empties the document. Call it after each test. */
export function unmountPage() {
  act(() => mounted?.unmount());
  mounted = null;
  document.body.innerHTML = "";
}

/**
 * Lets pending promises, effects and router updates finish. Under fake timers it runs only what is due now, so a
 * test that controls time still decides when a delay has passed.
 */
export async function settle(rounds = 3) {
  for (let i = 0; i < rounds; i += 1) {
    if (vi.isFakeTimers()) await act(async () => void (await vi.advanceTimersByTimeAsync(0)));
    else await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
  }
}

const textOf = (el: Element) => (el.textContent ?? "").replace(/\s+/g, " ").trim();
const nameOf = (el: Element) => el.getAttribute("aria-label") ?? textOf(el);
const matches = (el: Element, name: string | RegExp) => {
  const n = nameOf(el);
  return typeof name === "string" ? n === name : name.test(n);
};

const ROLE_SELECTORS: Record<string, string> = {
  heading: "h1,h2,h3,h4,h5,h6,[role=heading]",
  link: "a[href]",
  button: "button,[role=button]",
  alert: "[role=alert]",
  status: "[role=status]",
  progressbar: "[role=progressbar]",
  combobox: "select",
  textbox: "textarea,input[type=text],input:not([type])",
  main: "main",
  list: "ul,ol",
};

/** Every element with this role (and accessible name, when given). */
export function allByRole(role: string, name?: string | RegExp, within: ParentNode = document) {
  const selector = ROLE_SELECTORS[role] ?? `[role=${role}]`;
  return [...within.querySelectorAll(selector)].filter(
    (el) => name === undefined || matches(el, name),
  ) as HTMLElement[];
}

/** The one element with this role and name, or null. */
export function queryByRole(role: string, name?: string | RegExp, within?: ParentNode) {
  return allByRole(role, name, within)[0] ?? null;
}

/** The one element with this role and name; throws when it is missing. */
export function getByRole(role: string, name?: string | RegExp, within?: ParentNode) {
  const found = queryByRole(role, name, within);
  if (!found) throw new Error(`No ${role} named ${String(name)}`);
  return found;
}

/** Whether the page shows this text in some element of its own. */
export function hasText(text: string | RegExp): boolean {
  return [...document.body.querySelectorAll("*")].some((el) =>
    typeof text === "string" ? textOf(el) === text : text.test(textOf(el)),
  );
}

/** Clicks an element, as React sees a click. */
export async function click(el: Element) {
  await act(async () => {
    (el as HTMLElement).click();
  });
  await settle();
}

/** Types a value into a field or picks an option, as React sees it. */
export async function change(
  el: HTMLTextAreaElement | HTMLInputElement | HTMLSelectElement,
  value: string,
) {
  const proto = Object.getPrototypeOf(el) as object;
  const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
  await act(async () => {
    setter?.call(el, value);
    el.dispatchEvent(
      new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }),
    );
  });
}

/** The address the app has moved to, once it has left the page under test. */
export async function landedOn(): Promise<string> {
  await settle();
  return document.querySelector("[data-testid=elsewhere]")?.textContent ?? "";
}
