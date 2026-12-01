/**
 * The profile page (US-30, US-11), as its route renders it: a sign-in prompt for anyone not signed in; for the
 * shopper, who they are, how many searches they have kept and what they search most, signing out, and the delete
 * dialog, which loads only when asked for.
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
  unmount,
} from "@/test/helpers/routeHarness";
import { setAccountServiceForTests } from "@/lib/account/service";
import { AccountError, ACCOUNT_MESSAGES, type SavedPage } from "@/lib/account/types";
import { savedAt } from "@/lib/account/format";
import { setAuthServiceForTests } from "@/lib/auth/service";
import type { AuthState, AuthUser } from "@/lib/auth/types";
import { Route } from "@/routes/account";

vi.mock(
  "@tanstack/react-router",
  async () => (await import("./helpers/routeHarness")).routerModule,
);
vi.mock("@/components/shopsense/PageShell", () => ({
  PageShell: ({ children }: { children: ReactNode }) => <main>{children}</main>,
}));
// The memory list and the delete dialog have their own tests; here they only need to be there.
vi.mock("@/components/account/MemorySection", () => ({
  MemorySection: ({ userId }: { userId: string }) => <section>Memory for {userId}</section>,
}));
vi.mock("@/components/account/DeleteAccountDialog", () => ({
  default: ({ onClose }: { onClose: () => void }) => (
    <div role="dialog">
      Delete dialog
      <button type="button" onClick={onClose}>
        Cancel
      </button>
    </div>
  ),
}));

const Page = Route.options.component as ComponentType;
const T = Date.UTC(2026, 10, 20, 8, 0);

const item = (id: string, category: string | null, request = `Request ${id}`) => ({
  id,
  createdAt: T,
  request,
  category,
  topProduct: null,
});

/** The account service, answering searches() with `answer` (called again on each try). */
function searchesAnswer(answer: () => Promise<SavedPage>) {
  const searches = vi.fn(answer);
  setAccountServiceForTests({
    isMock: true,
    me: async () => ({ signedIn: true, displayName: null }),
    searches,
    search: async () => {
      throw new AccountError("notFound");
    },
  });
  return searches;
}

async function show(state: AuthState) {
  const control = controlledAuth(state);
  setAuthServiceForTests(control.auth);
  await mount(<Page />);
  return control;
}

const signedIn = (user: Partial<AuthUser> = {}): AuthState => ({
  status: "signedIn",
  user: { id: "acc-1", name: "Asha Rao", ...user },
});

/** The big number on the searches card, and the words after it. */
const countLine = () => document.querySelector('[aria-live="polite"]')?.parentElement?.textContent;

afterEach(() => {
  unmount();
  setAuthServiceForTests(null);
  setAccountServiceForTests(null);
});

describe("the profile page, not signed in", () => {
  it("asks the shopper to sign in, coming back here", async () => {
    await show({ status: "guest" });
    expect(heading()).toHaveTextContent("Your profile");
    expect(link(/Sign in/)?.getAttribute("href")).toBe("/sign-in?next=%2Faccount");
  });

  it("describes the page for the tab", () => {
    const head = (Route.options.head as () => { meta: Record<string, string>[] })();
    expect(head.meta[0]).toEqual({ title: "Your profile — ShopSense" });
  });
});

describe("the shopper's profile", () => {
  it("shows who they are: name, email, Google and since when", async () => {
    searchesAnswer(async () => ({ items: [], nextCursor: null }));
    await show(signedIn({ email: "asha@example.test", since: Date.UTC(2026, 2, 15) }));
    expect(heading()).toHaveTextContent("Asha Rao");
    expect(pageText()).toContain("asha@example.test");
    expect(pageText()).toContain("Signed in with Google");
    expect(pageText()).toContain("Member since March 2026");
    expect(pageText()).toContain("Memory for acc-1");
    expect(link(/What we keep, in full/)?.getAttribute("href")).toBe("/privacy");
  });

  it("leaves out the email and the date when Google gave none", async () => {
    searchesAnswer(async () => ({ items: [], nextCursor: null }));
    await show(signedIn({ id: "acc-2", name: null }));
    expect(heading()).toHaveTextContent("Your account");
    expect(pageText()).not.toContain("Member since");
    expect(pageText()).not.toContain("@");
  });

  it("signs out to the home page, and can't be pressed twice while it does", async () => {
    searchesAnswer(async () => ({ items: [], nextCursor: null }));
    let finish: () => void = () => undefined;
    const control = await show(signedIn());
    control.auth.signOut.mockImplementation(
      () => new Promise<undefined>((resolve) => (finish = () => resolve(undefined))),
    );
    await press(button("Sign out"));
    expect(control.auth.signOut).toHaveBeenCalledWith("/");
    expect(button("Sign out")).toBeDisabled();
    await act(async () => finish());
    expect(button("Sign out")).not.toBeDisabled();
  });

  it("opens the delete dialog only when asked, and closes it again", async () => {
    searchesAnswer(async () => ({ items: [], nextCursor: null }));
    await show(signedIn());
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    await press(button("Delete my account"));
    expect(byRole("dialog")[0]).toContain("Delete dialog");
    await press(button("Cancel"));
    expect(document.querySelector('[role="dialog"]')).toBeNull();
  });
});

describe("the searches card", () => {
  it("shows a placeholder count while the searches load", async () => {
    searchesAnswer(() => new Promise<SavedPage>(() => undefined));
    await show(signedIn());
    expect(countLine()).toBe("…saved searches");
  });

  it("with no searches: none saved, and no latest", async () => {
    searchesAnswer(async () => ({ items: [], nextCursor: null }));
    await show(signedIn());
    expect(countLine()).toBe("0saved searches");
    expect(pageText()).not.toContain("Latest");
    expect(link(/Open My searches/)?.getAttribute("href")).toBe("/my-searches");
    expect(link("Start a search")?.getAttribute("href")).toBe("/research");
  });

  it("with one search: says 'search', shows it as the latest, and no chart", async () => {
    searchesAnswer(async () => ({
      items: [item("a", "laptop", "Laptop for coding")],
      nextCursor: null,
    }));
    await show(signedIn());
    expect(countLine()).toBe("1saved search");
    expect(pageText()).toContain("Laptop for coding");
    expect(pageText()).toContain(`Saved ${savedAt(T)}`);
    expect(pageText()).not.toContain("What you research most");
  });

  it("ranks the three categories searched most, counting a search with none as Other", async () => {
    searchesAnswer(async () => ({
      items: [
        item("1", "air_fryer"),
        item("2", "laptop"),
        item("3", "laptop"),
        item("4", null),
        item("5", "laptop"),
        item("6", "air_fryer"),
        item("7", "phone"),
        item("8", "tv"),
      ],
      nextCursor: null,
    }));
    await show(signedIn());
    expect(countLine()).toBe("8saved searches");
    expect(pageText()).toContain("LatestRequest 1Saved");
    expect(pageText()).toContain("What you research most");
    const rows = [...document.querySelectorAll("section[aria-labelledby='searches-title'] li")];
    expect(rows.map((r) => r.textContent)).toEqual(["Laptop3", "Air fryer2", "Other1"]);
    const widths = rows.map((r) => (r.querySelector("[style]") as HTMLElement).style.width);
    expect(widths).toEqual(["100%", "67%", "33%"]);
  });

  it("with more searches than one page: a '+' on the count, and the chart says it reads the latest only", async () => {
    searchesAnswer(async () => ({ items: [item("1", "tv"), item("2", "tv")], nextCursor: "c2" }));
    await show(signedIn());
    expect(countLine()).toBe("2+saved searches");
    expect(pageText()).toContain("Most searched, in your latest 2");
  });

  it("says why the searches couldn't be read, and tries again when asked", async () => {
    let fail = true;
    const searches = searchesAnswer(async () => {
      if (fail) throw new AccountError("unavailable");
      return { items: [item("1", "tv")], nextCursor: null };
    });
    await show(signedIn());
    expect(countLine()).toBe("–saved searches");
    expect(byRole("alert")[0]).toContain(ACCOUNT_MESSAGES.unavailable);

    fail = false;
    await press(button("Try again"));
    expect(searches).toHaveBeenCalledTimes(2);
    expect(countLine()).toBe("1saved search");
    expect(document.querySelector('[role="alert"]')).toBeNull();
  });

  it("an unexpected failure gets the general message", async () => {
    searchesAnswer(async () => {
      throw new TypeError("boom");
    });
    await show(signedIn());
    expect(byRole("alert")[0]).toContain(ACCOUNT_MESSAGES.unknown);
  });

  it("a sign-in the backend no longer accepts is dropped, so the page asks to sign in again", async () => {
    searchesAnswer(async () => {
      throw new AccountError("signedOut");
    });
    const control = await show(signedIn());
    expect(control.auth.dropSession).toHaveBeenCalledTimes(1);
    expect(byRole("alert")[0]).toContain(ACCOUNT_MESSAGES.signedOut);
  });

  it("an answer that comes after the page has gone changes nothing", async () => {
    const answers: { ok: (p: SavedPage) => void; fail: (e: unknown) => void }[] = [];
    searchesAnswer(() => new Promise<SavedPage>((ok, fail) => answers.push({ ok, fail })));
    const control = await show(signedIn());
    act(() => control.set({ status: "guest" })); // the profile, and its card, go
    expect(heading()).toHaveTextContent("Your profile");
    await act(async () => answers[0]!.ok({ items: [item("1", "tv")], nextCursor: null }));
    await settle();
    expect(heading()).toHaveTextContent("Your profile");
    expect(document.getElementById("searches-title")).toBeNull();

    act(() => control.set(signedIn({ id: "acc-3" })));
    act(() => control.set({ status: "guest" }));
    await act(async () => answers[1]!.fail(new AccountError("signedOut")));
    await settle();
    expect(control.auth.dropSession).not.toHaveBeenCalled();
  });
});
