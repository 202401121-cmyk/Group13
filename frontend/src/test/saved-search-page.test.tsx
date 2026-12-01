/**
 * One saved search (US-30), as its route renders it: a sign-in prompt for anyone not signed in; for the shopper,
 * the saved results with when they were saved and what was asked, the same "couldn't find" for someone else's search
 * and a missing one, and what each failure says.
 */
import type { ComponentType, ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  button,
  byRole,
  controlledAuth,
  fakeRouter,
  heading,
  link,
  mount,
  pageText,
  press,
  unmount,
} from "@/test/helpers/routeHarness";
import { setAccountServiceForTests } from "@/lib/account/service";
import { AccountError, ACCOUNT_MESSAGES, type SavedSearch } from "@/lib/account/types";
import { savedAt } from "@/lib/account/format";
import { setAuthServiceForTests } from "@/lib/auth/service";
import { setShareServiceForTests } from "@/lib/share/service";
import { ShareError } from "@/lib/share/types";
import type { AuthState } from "@/lib/auth/types";
import type { ResearchResult } from "@/lib/results/types";
import { Route } from "@/routes/my-searches.$searchId";

const shown = vi.hoisted(() => ({ props: null as Record<string, unknown> | null }));

vi.mock(
  "@tanstack/react-router",
  async () => (await import("./helpers/routeHarness")).routerModule,
);
vi.mock("@/components/shopsense/PageShell", () => ({
  PageShell: ({ children }: { children: ReactNode }) => <main>{children}</main>,
}));
// The results view has its own tests: here it shows its heading and what goes before the results.
vi.mock("@/components/results/ResultsView", () => ({
  ResultsView: (props: { heading: string; before?: ReactNode } & Record<string, unknown>) => {
    shown.props = props;
    return (
      <section>
        <h1>{props.heading}</h1>
        {props.before}
      </section>
    );
  },
}));

const Page = Route.options.component as ComponentType;
const ID = "3f2a9c1e-8b7d-4e6f-a5c4-1d2e3f4a5b6c";
const FINISHED = Date.UTC(2026, 10, 20, 9, 0);
const result = { products: [] } as unknown as ResearchResult;

function account(search: (id: string) => Promise<SavedSearch>) {
  const spy = vi.fn(search);
  setAccountServiceForTests({
    isMock: true,
    me: async () => ({ signedIn: true, displayName: null }),
    searches: async () => ({ items: [], nextCursor: null }),
    search: spy,
  });
  return spy;
}

async function show(
  state: AuthState = { status: "signedIn", user: { id: "ss-1", name: "Asha" } },
  searchId = ID,
) {
  const control = controlledAuth(state);
  setAuthServiceForTests(control.auth);
  fakeRouter.params = { searchId };
  await mount(<Page />);
  return control;
}

afterEach(() => {
  unmount();
  fakeRouter.clear();
  shown.props = null;
  setAuthServiceForTests(null);
  setAccountServiceForTests(null);
});

describe("a saved search, not signed in", () => {
  it("asks the shopper to sign in, coming back to this search", async () => {
    await show({ status: "guest" }, "id with/odd parts");
    expect(heading()).toHaveTextContent("Saved search");
    expect(link(/Sign in/)?.getAttribute("href")).toBe(
      `/sign-in?next=${encodeURIComponent("/my-searches/id%20with%2Fodd%20parts")}`,
    );
    expect(link("My searches")?.getAttribute("href")).toBe("/my-searches");
  });

  it("describes the page for the tab", () => {
    const head = (Route.options.head as () => { meta: Record<string, string>[] })();
    expect(head.meta[0]).toEqual({ title: "Saved search — ShopSense" });
  });
});

describe("a saved search, signed in", () => {
  it("says it is opening the search until it comes", async () => {
    account(() => new Promise<SavedSearch>(() => undefined));
    await show();
    expect(byRole("status")).toEqual(["Opening your saved search…"]);
  });

  it("shows the saved results, when they were saved and what was asked, with no live session", async () => {
    const search = account(async (id) => ({
      id,
      request: "Air fryer under 8k for two",
      category: "air_fryer",
      finishedAt: FINISHED,
      result,
    }));
    await show();
    expect(search).toHaveBeenCalledWith(ID);
    expect(heading()).toHaveTextContent("Results for your air fryer");
    expect(pageText()).toContain(
      `Saved ${savedAt(FINISHED)}. You asked: “Air fryer under 8k for two”`,
    );
    expect(shown.props?.["result"]).toBe(result);
    expect(shown.props?.["sessionId"]).toBeNull();
  });

  it("offers its owner a read-only share link, and names the CSV file by its kind (US-37)", async () => {
    account(async (id) => ({
      id,
      request: "Air fryer under 8k for two",
      category: "air_fryer",
      finishedAt: FINISHED,
      result,
    }));
    const revoke = vi.fn(async () => {
      throw new ShareError("signedOut");
    });
    setShareServiceForTests({ isMock: true, create: vi.fn(), revoke, open: vi.fn() });
    const control = await show();
    expect(heading(2)).toHaveTextContent("Share these results");
    expect(shown.props?.["fileName"]).toBe("air_fryer");
    expect(link("My searches")?.getAttribute("data-print")).toBe("hide");
    await press(button("Turn off sharing"));
    expect(revoke).toHaveBeenCalledWith(ID);
    expect(control.auth.dropSession).toHaveBeenCalledTimes(1); // a sign-in no longer accepted: sign in again
    setShareServiceForTests(null);
  });

  it("says it couldn't find a search that isn't the shopper's, and points to their own", async () => {
    account(async () => {
      throw new AccountError("notFound");
    });
    await show();
    expect(heading()).toHaveTextContent(ACCOUNT_MESSAGES.notFound);
    expect(pageText()).toContain("It isn't one of the searches saved to your account.");
    expect(link("Go to My searches")?.getAttribute("href")).toBe("/my-searches");
  });

  it("says why it couldn't open the search, and tries again when asked", async () => {
    let fail = true;
    const search = account(async (id) => {
      if (fail) throw new AccountError("network");
      return {
        id,
        request: "Smartwatch for running",
        category: "smartwatch",
        finishedAt: FINISHED,
        result,
      };
    });
    await show();
    expect(heading()).toHaveTextContent("Saved search");
    expect(byRole("alert")[0]).toContain(ACCOUNT_MESSAGES.network);

    fail = false;
    await press(button("Try again"));
    expect(search).toHaveBeenCalledTimes(2);
    expect(heading()).toHaveTextContent("Results for your smartwatch");
  });

  it("an unexpected failure gets the general message", async () => {
    account(async () => {
      throw new TypeError("boom");
    });
    await show();
    expect(byRole("alert")[0]).toContain(ACCOUNT_MESSAGES.unknown);
  });

  it("drops a sign-in the backend no longer accepts, leaving the page to ask for sign-in", async () => {
    account(async () => {
      throw new AccountError("signedOut");
    });
    const control = await show();
    expect(control.auth.dropSession).toHaveBeenCalledTimes(1);
    expect(document.querySelector('[role="alert"]')).toBeNull();
    expect(byRole("status")).toEqual(["Opening your saved search…"]);
  });
});
