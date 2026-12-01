/**
 * My searches (US-30), as its route renders it: a sign-in prompt for anyone not signed in; for the shopper, their
 * saved searches day by day with the filter, Show more and where focus goes after it, and what each failure says.
 */
import { act, type ComponentType, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  button,
  byRole,
  controlledAuth,
  heading,
  link,
  mount,
  pageText,
  press,
  settle,
  typeInto,
  unmount,
} from "@/test/helpers/routeHarness";
import { setAccountServiceForTests } from "@/lib/account/service";
import {
  AccountError,
  ACCOUNT_MESSAGES,
  type SavedPage,
  type SavedSearchItem,
} from "@/lib/account/types";
import { dayHeading, savedAt } from "@/lib/account/format";
import { setAuthServiceForTests } from "@/lib/auth/service";
import type { AuthState } from "@/lib/auth/types";
import { Route } from "@/routes/my-searches.index";

vi.mock(
  "@tanstack/react-router",
  async () => (await import("./helpers/routeHarness")).routerModule,
);
vi.mock("@/components/shopsense/PageShell", () => ({
  PageShell: ({ children }: { children: ReactNode }) => <main>{children}</main>,
}));

const Page = Route.options.component as ComponentType;
const DAY1 = new Date(2026, 10, 20, 15, 0).getTime();
const DAY2 = new Date(2026, 10, 18, 9, 30).getTime();

function item(id: string, over: Partial<SavedSearchItem> = {}): SavedSearchItem {
  return {
    id,
    createdAt: DAY1,
    request: `Request ${id}`,
    category: "laptop",
    topProduct: null,
    ...over,
  };
}

type Answer = { ok: (p: SavedPage) => void; fail: (e: unknown) => void };

/** The account service, answering each searches() call when the test says (or at once, with `pages`). */
function account(pages?: (cursor: string | null) => Promise<SavedPage>) {
  const answers: Answer[] = [];
  const searches = vi.fn(
    (cursor?: string | null) =>
      pages?.(cursor ?? null) ?? new Promise<SavedPage>((ok, fail) => answers.push({ ok, fail })),
  );
  setAccountServiceForTests({
    isMock: true,
    me: async () => ({ signedIn: true, displayName: null }),
    searches,
    search: async () => {
      throw new AccountError("notFound");
    },
  });
  /** Gives the oldest unanswered call its answer, and lets the page show it. */
  const answer = async (outcome: SavedPage | Error) => {
    const next = answers.shift()!;
    await act(async () => (outcome instanceof Error ? next.fail(outcome) : next.ok(outcome)));
    await settle();
  };
  return { searches, answer };
}

async function show(state: AuthState = { status: "signedIn", user: { id: "ms-1", name: "Asha" } }) {
  const control = controlledAuth(state);
  setAuthServiceForTests(control.auth);
  await mount(<Page />);
  return control;
}

const filterBox = () => document.querySelector<HTMLInputElement>('input[type="search"]')!;
const rows = () => [...document.querySelectorAll<HTMLAnchorElement>("a[data-index]")];
const rowNames = () => rows().map((r) => r.querySelector("span span")?.textContent);
const filterStatus = () => document.querySelector("p.sr-only[role='status']")?.textContent;

afterEach(() => {
  unmount();
  setAuthServiceForTests(null);
  setAccountServiceForTests(null);
  vi.restoreAllMocks();
});

describe("My searches, not signed in", () => {
  it("asks the shopper to sign in, coming back here", async () => {
    await show({ status: "guest" });
    expect(heading()).toHaveTextContent("My searches");
    expect(link(/Sign in/)?.getAttribute("href")).toBe("/sign-in?next=%2Fmy-searches");
  });

  it("describes the page for the tab", () => {
    const head = (Route.options.head as () => { meta: Record<string, string>[] })();
    expect(head.meta[0]).toEqual({ title: "My searches — ShopSense" });
  });
});

describe("the saved list", () => {
  it("says it is loading until the searches come", async () => {
    account();
    await show();
    expect(byRole("status")).toEqual(["Loading your saved searches…"]);
  });

  it("with nothing saved yet, says so and offers a search", async () => {
    account(async () => ({ items: [], nextCursor: null }));
    await show();
    expect(pageText()).toContain(
      "No saved searches yet. Searches you finish while signed in are saved here.",
    );
    expect(link(/Start a search/)?.getAttribute("href")).toBe("/research");
  });

  it("groups the searches by day, newest first, each with its kind, best match and time", async () => {
    account(async () => ({
      items: [
        item("a1", { topProduct: "Nova Book 14" }),
        item("a2", { category: "blender" }),
        item("a3", { category: null, createdAt: DAY2 }),
      ],
      nextCursor: null,
    }));
    await show();
    expect(pageText()).toContain("3 saved, newest first. Open one to see its results again.");
    const days = [...document.querySelectorAll("section[aria-label]")];
    expect(days.map((d) => d.getAttribute("aria-label"))).toEqual([
      dayHeading(DAY1),
      dayHeading(DAY2),
    ]);
    expect(days.map((d) => d.querySelectorAll("li").length)).toEqual([2, 1]);
    expect(rows().map((r) => r.getAttribute("href"))).toEqual([
      "/my-searches/a1",
      "/my-searches/a2",
      "/my-searches/a3",
    ]);
    const details = rows().map((r) => r.querySelector("span span + span")?.textContent);
    expect(details).toEqual([
      `Laptop · Best match: Nova Book 14 · saved ${savedAt(DAY1)}`,
      `Blender · Nothing ranked · saved ${savedAt(DAY1)}`,
      `Nothing ranked · saved ${savedAt(DAY2)}`,
    ]);
    // A kind with its own picture gets it; any other kind, and none, get the parcel.
    const icons = rows().map((r) => r.querySelector("svg")?.getAttribute("class") ?? "");
    expect(icons[0]).toContain("lucide-laptop");
    expect(icons[1]).toContain("lucide-package");
    expect(icons[2]).toContain("lucide-package");
    expect(button("Show more")).toBeUndefined();
    expect(filterStatus()).toBe("");
  });

  it("filters as the shopper types, and says how many match", async () => {
    account(async () => ({
      items: [
        item("a1", { request: "Laptop for coding" }),
        item("a2"),
        item("a3", { category: "tv" }),
      ],
      nextCursor: null,
    }));
    await show();
    typeInto(filterBox(), "tv");
    expect(rowNames()).toEqual(["Request a3"]);
    expect(filterStatus()).toBe("1 of the 3 searches shown matches.");

    typeInto(filterBox(), "laptop");
    expect(rowNames()).toEqual(["Laptop for coding", "Request a2"]);
    expect(filterStatus()).toBe("2 of the 3 searches shown match.");

    typeInto(filterBox(), "  blender ");
    expect(rows()).toEqual([]);
    expect(pageText()).toContain("No saved search matches “blender”.");
  });

  it("with more to load, a match it can't find yet is worth looking further back for", async () => {
    account(async () => ({ items: [item("a1"), item("a2")], nextCursor: "c2" }));
    await show();
    expect(pageText()).toContain("2+ saved, newest first.");
    typeInto(filterBox(), "blender");
    expect(pageText()).toContain(
      "No saved search matches “blender” in the 2 shown so far. Show more to look further back.",
    );
  });
});

describe("when the searches can't be read", () => {
  it("says why, and tries again when asked", async () => {
    const svc = account();
    await show();
    await svc.answer(new AccountError("unavailable"));
    expect(byRole("alert")[0]).toContain(ACCOUNT_MESSAGES.unavailable);
    await press(button("Try again"));
    expect(svc.searches).toHaveBeenCalledTimes(2);
    expect(byRole("status")).toEqual(["Loading your saved searches…"]);
    await svc.answer({ items: [item("a1")], nextCursor: null });
    expect(rowNames()).toEqual(["Request a1"]);
  });

  it("an unexpected failure gets the general message", async () => {
    const svc = account();
    await show();
    await svc.answer(new TypeError("boom"));
    expect(byRole("alert")[0]).toContain(ACCOUNT_MESSAGES.unknown);
  });

  it("drops a sign-in the backend no longer accepts, and asks to sign in again", async () => {
    const svc = account();
    const control = await show();
    await svc.answer(new AccountError("signedOut"));
    expect(control.auth.dropSession).toHaveBeenCalledTimes(1);
    expect(byRole("alert")[0]).toContain(ACCOUNT_MESSAGES.signedOut);
  });
});

describe("Show more", () => {
  async function twoPages() {
    const svc = account();
    const control = await show();
    await svc.answer({ items: [item("a1"), item("a2")], nextCursor: "c2" });
    return { svc, control };
  }

  it("loads the next page once, and moves focus to the first search it added", async () => {
    const { svc } = await twoPages();
    const more = button("Show more")!;
    more.focus();
    await press(more);
    expect(svc.searches).toHaveBeenLastCalledWith("c2");
    expect(more).toHaveTextContent("Loading…");
    expect(more).toHaveAttribute("aria-disabled", "true");
    await press(more); // pressed again while loading: no second call
    expect(svc.searches).toHaveBeenCalledTimes(2);

    await svc.answer({ items: [item("b1"), item("b2")], nextCursor: null });
    expect(rowNames()).toEqual(["Request a1", "Request a2", "Request b1", "Request b2"]);
    expect(document.activeElement).toBe(rows()[2]);
    expect(button("Show more")).toBeUndefined();
    expect(pageText()).toContain("4 saved, newest first.");
  });

  it("moves focus from nowhere too, as when the browser reports no focused element", async () => {
    const { svc } = await twoPages();
    await press(button("Show more"));
    const focus = vi.spyOn(document, "activeElement", "get").mockReturnValue(null);
    await svc.answer({ items: [item("b1")], nextCursor: "c3" });
    focus.mockRestore();
    expect(document.activeElement).toBe(rows()[2]);
  });

  it("leaves focus where the shopper moved it while loading", async () => {
    const { svc } = await twoPages();
    const more = button("Show more")!;
    more.focus();
    await press(more);
    filterBox().focus();
    await svc.answer({ items: [item("b1")], nextCursor: null });
    expect(document.activeElement).toBe(filterBox());
  });

  it("with none of the new searches matching the filter, stays on Show more while there is more", async () => {
    const { svc } = await twoPages();
    typeInto(filterBox(), "a");
    const more = button("Show more")!;
    more.focus();
    await press(more);
    await svc.answer({
      items: [item("x1", { request: "Blender", category: "kitchen" })],
      nextCursor: "c3",
    });
    expect(document.activeElement).toBe(button("Show more"));
  });

  it("with none matching and nothing left, goes to the last search shown", async () => {
    const { svc } = await twoPages();
    typeInto(filterBox(), "request a");
    const more = button("Show more")!;
    more.focus();
    await press(more);
    await svc.answer({
      items: [item("x1", { request: "Blender", category: "kitchen" })],
      nextCursor: null,
    });
    expect(button("Show more")).toBeUndefined();
    expect(document.activeElement).toBe(rows().at(-1));
    expect(rowNames()).toEqual(["Request a1", "Request a2"]);
  });

  it("with nothing shown at all and nothing left, goes back to the filter box", async () => {
    const { svc } = await twoPages();
    typeInto(filterBox(), "blender");
    const more = button("Show more")!;
    more.focus();
    await press(more);
    await svc.answer({
      items: [item("x1", { request: "Phone", category: "phone" })],
      nextCursor: null,
    });
    expect(rows()).toEqual([]);
    expect(document.activeElement).toBe(filterBox());
  });

  it("says when the next page couldn't be loaded, keeps the list and lets the shopper try again", async () => {
    const { svc } = await twoPages();
    const more = button("Show more")!;
    more.focus();
    await press(more);
    await svc.answer(new AccountError("network"));
    expect(byRole("alert")[0]).toContain(ACCOUNT_MESSAGES.network);
    expect(rowNames()).toEqual(["Request a1", "Request a2"]);
    expect(button("Show more")).toHaveAttribute("aria-disabled", "false");
    expect(document.activeElement).toBe(button("Show more"));
  });

  it("a sign-in that ended while loading more is dropped", async () => {
    const { svc, control } = await twoPages();
    await press(button("Show more"));
    await svc.answer(new AccountError("signedOut"));
    expect(control.auth.dropSession).toHaveBeenCalledTimes(1);
    expect(byRole("alert")[0]).toContain(ACCOUNT_MESSAGES.signedOut);
  });
});
