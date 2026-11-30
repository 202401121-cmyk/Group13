/**
 * A stand-in for @tanstack/react-router, for tests that render a route module's own component (US-32). A test file
 * mocks the router with `routerModule`; the route's `Route.options.component` then reads its params and search from
 * `fakeRouter`, its links are plain anchors with the address they would open, and `navigate` and the leave blocker
 * are recorded. No real router, history or network.
 */
import {
  act,
  useSyncExternalStore,
  type AnchorHTMLAttributes,
  type ReactElement,
  type ReactNode,
} from "react";
import { createRoot, type Root } from "react-dom/client";
import { vi } from "vitest";
import type { AuthService, AuthState } from "@/lib/auth/types";

type Params = Record<string, string>;
type Search = Record<string, unknown>;
type BlockArgs = { current: { pathname: string }; next: { pathname: string } };
interface BlockerOptions {
  shouldBlockFn: (args: BlockArgs) => boolean;
}
interface NavigateOptions {
  to: string;
  params?: Params;
  search?: Search;
  replace?: boolean;
}

/** The address a link or navigation goes to: `to` with its params filled in, then the search. */
export function hrefOf(to: string, params?: Params, search?: Search): string {
  const path = to.replace(/\$(\w+)/g, (_, name: string) =>
    encodeURIComponent(params?.[name] ?? ""),
  );
  const query = new URLSearchParams(
    Object.entries(search ?? {}).map(([k, v]) => [k, String(v)] as [string, string]),
  ).toString();
  return query ? `${path}?${query}` : path;
}

const listeners = new Set<() => void>();
const tell = () => listeners.forEach((l) => l());
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => void listeners.delete(l);
};

let blocked = false;
let search: Search = {};
const idleBlocker = { status: "idle" as const, proceed: undefined, reset: undefined };

export const fakeRouter = {
  params: {} as Params,
  /** What useBlocker was last given, so a test can ask whether a move would be blocked. */
  blockerOptions: null as BlockerOptions | null,
  navigate: vi.fn(async (opts: NavigateOptions) => {
    if (opts.search) fakeRouter.setSearch(opts.search);
  }),
  proceed: vi.fn(() => fakeRouter.setBlocked(false)),
  reset: vi.fn(() => fakeRouter.setBlocked(false)),
  get search(): Search {
    return search;
  },
  setSearch(next: Search) {
    search = next;
    tell();
  },
  /** The shopper tries to leave the page: the blocker holds the move until proceed or reset. */
  setBlocked(next: boolean) {
    blocked = next;
    tell();
  },
  /** Back to a page with no params, no search and nothing recorded. */
  clear() {
    fakeRouter.params = {};
    fakeRouter.blockerOptions = null;
    search = {};
    blocked = false;
    fakeRouter.navigate.mockClear();
    fakeRouter.proceed.mockClear();
    fakeRouter.reset.mockClear();
  },
};

const blockedBlocker = {
  status: "blocked" as const,
  proceed: () => fakeRouter.proceed(),
  reset: () => fakeRouter.reset(),
};

/** The Link stand-in: an anchor with the address it would open and the link's other attributes (such as data-index). */
function fakeLink({
  to,
  params,
  search: linkSearch,
  children,
  ...rest
}: {
  to: string;
  params?: Params;
  search?: Search;
  children?: ReactNode;
} & Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "href">) {
  return (
    <a
      {...rest}
      href={hrefOf(to, params, linkSearch)}
      onClick={(e) => e.preventDefault() /* no page to go to in the test */}
    >
      {children}
    </a>
  );
}

/** The module the tests put in place of @tanstack/react-router. */
export const routerModule = {
  createFileRoute: () => (options: Record<string, unknown>) => ({
    options,
    useParams: () => fakeRouter.params,
    useSearch: () => useSyncExternalStore(subscribe, () => search),
  }),
  Link: fakeLink,
  useNavigate: () => fakeRouter.navigate,
  useBlocker: (options: BlockerOptions) => {
    fakeRouter.blockerOptions = options;
    return useSyncExternalStore(subscribe, () => (blocked ? blockedBlocker : idleBlocker));
  },
  useRouterState: () => "/",
};

/** A sign-in the test controls: its state, a way to change it, and the calls the page made. */
export function controlledAuth(initial: AuthState) {
  let current = initial;
  const watchers = new Set<(s: AuthState) => void>();
  const auth = {
    isMock: true,
    current: () => current,
    subscribe: (l: (s: AuthState) => void) => {
      watchers.add(l);
      return () => void watchers.delete(l);
    },
    start: () => undefined,
    signIn: vi.fn(async (_returnTo: string) => undefined),
    signOut: vi.fn(async (_then: string) => undefined),
    accessToken: async () => null,
    refreshedToken: async () => null,
    dropSession: vi.fn(async () => undefined),
  } satisfies AuthService;
  return {
    auth,
    set(next: AuthState) {
      current = next;
      watchers.forEach((l) => l(next));
    },
  };
}

let root: Root | null = null;

/** Renders a page with React itself (as the other page tests do), runs its effects, and lets its promises settle. */
export async function mount(element: ReactElement): Promise<HTMLElement> {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  await act(async () => root!.render(element));
  await settle();
  return host;
}

/** Lets pending promises (a service's answer, a chunk loading) finish, and React show what they changed. */
export async function settle(): Promise<void> {
  for (let i = 0; i < 3; i++) await act(async () => new Promise((r) => setTimeout(r, 0)));
}

export function unmount(): void {
  if (root) act(() => root!.unmount());
  root = null;
  document.body.innerHTML = "";
}

const text = (el: Element) => (el.textContent ?? "").replace(/\s+/g, " ").trim();
const named = (el: Element, name: string | RegExp) =>
  typeof name === "string" ? text(el) === name : name.test(text(el));

/** The one heading of this level on the page. */
export function heading(level = 1): HTMLHeadingElement {
  const all = document.querySelectorAll<HTMLHeadingElement>(`h${level}`);
  if (all.length !== 1) throw new Error(`expected one h${level}, found ${all.length}`);
  return all[0]!;
}

/** A link by its text, or undefined. */
export function link(name: string | RegExp): HTMLAnchorElement | undefined {
  return [...document.querySelectorAll("a")].find((a) => named(a, name));
}

/** A button by its text, or undefined. */
export function button(name: string | RegExp): HTMLButtonElement | undefined {
  return [...document.querySelectorAll("button")].find((b) => named(b, name));
}

/** Every element with this role, by its text. */
export function byRole(role: string): string[] {
  return [...document.querySelectorAll(`[role="${role}"]`)].map(text);
}

/** Presses a button as the shopper would, and lets what it starts finish. */
export async function press(target: HTMLElement | undefined): Promise<void> {
  if (!target) throw new Error("nothing to press");
  await act(async () => target.click());
  await settle();
}

/** The page's visible words, in one line. */
export function pageText(): string {
  return text(document.body);
}

/** Types into a text box as the shopper would: React hears the change. */
export function typeInto(input: HTMLInputElement, value: string): void {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  act(() => {
    setter?.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

/** Makes a change outside the page (a service's news, the browser's), and lets the page show it. */
export async function update(change: () => void): Promise<void> {
  await act(async () => change());
  await settle();
}
