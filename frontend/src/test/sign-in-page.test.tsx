/**
 * The sign-in page (US-30), as its route renders it: where it sends the shopper back to, Google's button and what
 * it does while waiting, a failed sign-in's sentence, no sign-in on a site without it, and the signed-in view.
 */
import { act, type ComponentType } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  button,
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
import { AccountError } from "@/lib/account/types";
import { setAuthServiceForTests } from "@/lib/auth/service";
import { SIGN_IN_FAILED, type AuthState } from "@/lib/auth/types";
import { Route } from "@/routes/sign-in";

vi.mock(
  "@tanstack/react-router",
  async () => (await import("./helpers/routeHarness")).routerModule,
);
vi.mock("@/components/shopsense/ThemeToggle", () => ({ ThemeToggle: () => null }));

const Page = Route.options.component as ComponentType;
const validateSearch = Route.options.validateSearch as (s: Record<string, unknown>) => {
  next?: string;
};

async function show(state: AuthState, search: Record<string, unknown> = {}) {
  setAccountServiceForTests({
    isMock: true,
    me: async () => ({ signedIn: true, displayName: null }),
    searches: async () => ({ items: [], nextCursor: null }),
    search: async () => {
      throw new AccountError("notFound");
    },
  });
  const control = controlledAuth(state);
  setAuthServiceForTests(control.auth);
  fakeRouter.setSearch(search);
  await mount(<Page />);
  return control;
}

afterEach(() => {
  unmount();
  fakeRouter.clear();
  setAuthServiceForTests(null);
  setAccountServiceForTests(null);
});

describe("the sign-in page's address", () => {
  it("keeps a path on this site to come back to", () => {
    expect(validateSearch({ next: "/account" })).toEqual({ next: "/account" });
  });

  it("never sends the shopper to another site, or back into a search's own pages", () => {
    expect(validateSearch({ next: "//evil.example" })).toEqual({ next: "/" });
    expect(validateSearch({ next: "/s/sess_abc123/results" })).toEqual({ next: "/" });
  });

  it("ignores a return address that isn't text", () => {
    expect(validateSearch({ next: 42 })).toEqual({});
    expect(validateSearch({})).toEqual({});
  });

  it("describes the page for the tab and for search engines", () => {
    const head = (Route.options.head as () => { meta: Record<string, string>[] })();
    expect(head.meta[0]).toEqual({ title: "Sign in — ShopSense" });
    expect(head.meta[1]?.["content"]).toContain("Sign in with Google");
  });
});

describe("signing in", () => {
  it("offers Google, guest searching and the privacy page", async () => {
    await show({ status: "guest" });
    expect(heading()).toHaveTextContent("Sign in to ShopSense");
    expect(button("Continue with Google")).not.toBeDisabled();
    expect(link("Search as a guest")?.getAttribute("href")).toBe("/research");
    expect(link("Privacy")?.getAttribute("href")).toBe("/privacy");
    expect(link("Home")?.getAttribute("href")).toBe("/");
    expect(pageText()).toContain("Every search you finish is kept, with its sources");
    expect(document.querySelector('[role="alert"]')).toBeNull();
  });

  it("sends the shopper to Google, coming back to My searches by default, and waits with a spinner", async () => {
    let finish: () => void = () => undefined;
    const control = await show({ status: "guest" });
    control.auth.signIn.mockImplementation(
      () => new Promise<undefined>((resolve) => (finish = () => resolve(undefined))),
    );
    const google = button("Continue with Google")!;
    await press(google);
    expect(control.auth.signIn).toHaveBeenCalledWith("/my-searches");
    expect(google).toBeDisabled();
    expect(google.querySelector(".animate-spin")).not.toBeNull();

    await act(async () => finish());
    expect(google).not.toBeDisabled();
    expect(google.querySelector(".animate-spin")).toBeNull();
  });

  it("comes back to the page the shopper came from", async () => {
    const control = await show({ status: "guest" }, { next: "/account" });
    await press(button("Continue with Google"));
    expect(control.auth.signIn).toHaveBeenCalledWith("/account");
  });

  it("can't be pressed while the sign-in is still being read", async () => {
    await show({ status: "loading" });
    expect(button("Continue with Google")).toBeDisabled();
  });

  it("says when signing in with Google failed", async () => {
    await show({ status: "guest", error: SIGN_IN_FAILED });
    expect(document.querySelector('[role="alert"]')).toHaveTextContent(SIGN_IN_FAILED);
    expect(button("Continue with Google")).toBeDefined();
  });

  it("on a site without sign-in, says so and offers guest searching only", async () => {
    await show({ status: "unavailable" });
    expect(pageText()).toContain(
      "Sign-in isn't available on this site. You can still search as a guest.",
    );
    expect(button("Continue with Google")).toBeUndefined();
    expect(link("Search as a guest")?.getAttribute("href")).toBe("/research");
  });
});

describe("already signed in", () => {
  it("names the account with its email, and goes on to My searches", async () => {
    await show({
      status: "signedIn",
      user: { id: "si-1", name: "Asha Rao", email: "asha@example.test" },
    });
    expect(heading()).toHaveTextContent("You're signed in");
    expect(pageText()).toContain(
      "As Asha Rao (asha@example.test). Your finished searches are kept",
    );
    expect(link("Go to My searches")?.getAttribute("href")).toBe("/my-searches");
    expect(link("Continue")).toBeUndefined();
    expect(link("Start a search")?.getAttribute("href")).toBe("/research");
    expect(button("Continue with Google")).toBeUndefined();
  });

  it("without an email, and continues to the page the shopper came from", async () => {
    await show({ status: "signedIn", user: { id: "si-2", name: "Ravi K" } }, { next: "/account" });
    expect(pageText()).toContain("As Ravi K. Your finished searches are kept");
    expect(link("Continue")?.getAttribute("href")).toBe("/account");
    expect(link("Go to My searches")).toBeUndefined();
  });
});
