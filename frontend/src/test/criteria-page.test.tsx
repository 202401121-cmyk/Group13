/**
 * The criteria page (/s/$sessionId/criteria, step 2 of 3), drawn by its route module in a real router (US-32): what
 * it shows while the session and the criteria load, when either is missing or fails, and once the criteria are in,
 * with each one's labels and the way on to the questions. The interview hook is a stand-in the test sets.
 */
import type { AnyRoute } from "@tanstack/react-router";
import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Route } from "@/routes/s.$sessionId.criteria";
import { SESSION_ID, brief, criteria, fakeInterview, questionStep } from "./helpers/fakeInterview";
import {
  click,
  getByRole,
  hasText,
  landedOn,
  queryByRole,
  renderPage,
  unmountPage,
} from "./helpers/memoryRouter";

vi.mock(
  "@/lib/interview/useInterview",
  async () => (await import("./helpers/fakeInterview")).interviewModule,
);

afterEach(() => {
  unmountPage();
  fakeInterview.reset();
});

const open = () =>
  renderPage(Route as AnyRoute, {
    path: "/s/$sessionId/criteria",
    url: `/s/${SESSION_ID}/criteria`,
  });
const start = () => getByRole("button", /^(Start|Continue) the questions$/) as HTMLButtonElement;

describe("the criteria page", () => {
  it("names itself in the browser tab, and keeps out of search engines", () => {
    const { meta } = (Route.options.head as () => { meta: object[] })();
    expect(meta).toContainEqual({ title: "What matters for this product — ShopSense" });
    expect(meta).toContainEqual({ name: "robots", content: "noindex" });
  });

  it("reads the interview of the session in its address", async () => {
    await open();
    expect(fakeInterview.askedFor).toContain(SESSION_ID);
  });

  it("says it is loading until the session has been read", async () => {
    await open();
    expect(getByRole("status", "Loading")).toBeTruthy();
    act(() => fakeInterview.set({ session: { id: SESSION_ID, brief }, ready: false }));
    expect(getByRole("status", "Loading")).toBeTruthy();
    expect(queryByRole("heading", /^What matters for a/)).toBeNull();
  });

  it("says the search can't be found when this tab has no such session", async () => {
    fakeInterview.set({ session: null, ready: true });
    await open();
    expect(getByRole("heading", "We couldn't find this search")).toBeTruthy();
    expect(getByRole("link", "Describe what you need").getAttribute("href")).toBe("/research");
  });

  it("shows placeholders while the criteria load, and the questions can't start yet", async () => {
    fakeInterview.open({ phase: "loading-criteria", criteria: [] });
    await open();
    expect(getByRole("heading", "What matters for a laptop")).toBeTruthy();
    const loading = getByRole("list", "Loading criteria");
    expect(loading.querySelectorAll("li")).toHaveLength(6);
    expect(loading.parentElement?.getAttribute("aria-busy")).toBe("true");
    expect(start().disabled).toBe(true);
    expect(hasText("Comparing on")).toBe(false);
  });

  it("says why the criteria failed, and Try again asks for them again", async () => {
    fakeInterview.open({ phase: "criteria-error", error: "The server took too long." });
    await open();
    expect(getByRole("alert").textContent).toContain("The server took too long.");
    expect(start().disabled).toBe(true);
    expect(hasText("Comparing on")).toBe(false);
    await click(getByRole("button", "Try again"));
    expect(fakeInterview.retryCriteria).toHaveBeenCalledOnce();
  });

  it("has a plain sentence for a failure that came with no message", async () => {
    fakeInterview.open({ phase: "criteria-error", error: null, fallback: true });
    await open();
    expect(getByRole("alert").textContent).toContain("We couldn't load the criteria.");
    expect(hasText(/We're using a standard list/)).toBe(false);
  });

  it("lists each criterion with its meaning, and marks value for money and lower is better", async () => {
    fakeInterview.open();
    await open();
    for (const c of criteria) {
      expect(getByRole("heading", new RegExp(`^${c.title}`))).toBeTruthy();
      expect(hasText(c.definition)).toBe(true);
    }
    const row = (title: string) => getByRole("heading", new RegExp(`^${title}`)).closest("li")!;
    expect(row("Price").textContent).toContain("Value for money");
    expect(row("Price").textContent).toContain("Lower is better");
    expect(row("CPU speed").textContent).not.toContain("Value for money");
    expect(row("CPU speed").textContent).not.toContain("Lower is better");
    expect(hasText("Comparing on")).toBe(true);
    expect(hasText(/We're using a standard list/)).toBe(false);
  });

  it("says when the criteria are the standard list for the product", async () => {
    fakeInterview.open({ fallback: true });
    await open();
    expect(hasText("We're using a standard list for this kind of product.")).toBe(true);
  });

  it("calls a product it wasn't told a product", async () => {
    fakeInterview.open();
    fakeInterview.set({ session: { id: SESSION_ID, brief: { ...brief, product: null } } });
    await open();
    expect(getByRole("heading", "What matters for a product")).toBeTruthy();
  });

  it("Start the questions opens the questions page", async () => {
    fakeInterview.open();
    await open();
    expect(start().textContent).toContain("Start the questions");
    await click(start());
    expect(await landedOn()).toBe(`/s/${SESSION_ID}/questions`);
  });

  it("offers to continue once the questions have begun, or to change the request", async () => {
    fakeInterview.open({ phase: "asking", step: questionStep("cpu") });
    await open();
    expect(start().textContent).toContain("Continue the questions");
    expect(getByRole("link", "Change my request").getAttribute("href")).toBe("/research");
  });
});
