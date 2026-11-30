/**
 * The page after an account is deleted (US-11), as its route renders it: "deleted" only when this tab deleted one
 * and nobody is signed in, "still here" to someone signed in, "nothing to confirm" otherwise, and nothing at all
 * until both are known.
 */
import { act, type ComponentType, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  controlledAuth,
  heading,
  link,
  mount,
  pageText,
  unmount,
} from "@/test/helpers/routeHarness";
import { DELETED_KEY } from "@/lib/account/memory";
import { setAuthServiceForTests } from "@/lib/auth/service";
import type { AuthState } from "@/lib/auth/types";
import { Route } from "@/routes/account_.deleted";

vi.mock(
  "@tanstack/react-router",
  async () => (await import("./helpers/routeHarness")).routerModule,
);
vi.mock("@/components/shopsense/PageShell", () => ({
  PageShell: ({ children }: { children: ReactNode }) => <main>{children}</main>,
}));

const Page = Route.options.component as ComponentType;

async function show(state: AuthState) {
  const control = controlledAuth(state);
  setAuthServiceForTests(control.auth);
  await mount(<Page />);
  return control;
}

afterEach(() => {
  unmount();
  setAuthServiceForTests(null);
  sessionStorage.clear();
  vi.restoreAllMocks();
});

describe("the account-deleted page", () => {
  it("is named in the tab and kept out of search engines", () => {
    const head = (Route.options.head as () => { meta: Record<string, string>[] })();
    expect(head.meta).toEqual([
      { title: "Your account is deleted — ShopSense" },
      { name: "robots", content: "noindex" },
    ]);
  });

  it("says nothing while the sign-in is still being read, then says what is true", async () => {
    sessionStorage.setItem(DELETED_KEY, "1");
    const control = await show({ status: "loading" });
    expect(heading()).toHaveTextContent("Your account");
    expect(heading()).toHaveClass("sr-only");
    expect(heading().closest("section")).toHaveAttribute("aria-busy", "true");

    act(() => control.set({ status: "guest" }));
    expect(heading()).toHaveTextContent("Your account is deleted");
    expect(heading().closest("section")).toHaveAttribute("aria-busy", "false");
  });

  it("confirms the delete made in this tab, with what went and where to go next", async () => {
    sessionStorage.setItem(DELETED_KEY, "1");
    await show({ status: "guest" });
    expect(heading()).toHaveTextContent("Your account is deleted");
    expect(pageText()).toContain("We deleted every request and search saved with your account");
    expect(pageText()).toContain("A guest's search is never linked to anyone.");
    expect(link("Start a search")?.getAttribute("href")).toBe("/research");
    expect(link("Go home")?.getAttribute("href")).toBe("/");
  });

  it("tells someone still signed in that their account is still here", async () => {
    sessionStorage.setItem(DELETED_KEY, "1");
    await show({ status: "signedIn", user: { id: "d1", name: "Asha Rao" } });
    expect(heading()).toHaveTextContent("Your account is still here");
    expect(pageText()).not.toContain("We deleted every request");
    expect(link("Go to your profile")?.getAttribute("href")).toBe("/account");
  });

  it("has nothing to confirm when no account was deleted in this tab", async () => {
    await show({ status: "guest" });
    expect(heading()).toHaveTextContent("Nothing to confirm here");
    expect(pageText()).toContain(
      "No account was deleted in this browser tab, and nobody is signed in.",
    );
    expect(link("Start a search")?.getAttribute("href")).toBe("/research");
    expect(link("Go home")?.getAttribute("href")).toBe("/");
  });

  it("has nothing to confirm when the tab's storage can't be read", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage blocked");
    });
    await show({ status: "unavailable" });
    expect(heading()).toHaveTextContent("Nothing to confirm here");
  });
});
