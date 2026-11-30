/**
 * The home page and the older /criteria link, each drawn by its own route module in a real router (US-32). The home
 * page shows what ShopSense does and starts a search from its box; /criteria moves a confirmed brief into its
 * session's criteria page, or says there is no brief yet.
 */
import type { AnyRoute } from "@tanstack/react-router";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { Route as CriteriaRoute } from "@/routes/criteria";
import { Route as HomeRoute } from "@/routes/index";
import { CONFIRMED_KEY, CONFIRMED_SESSION_KEY, loadSession } from "@/lib/session/store";
import type { Brief } from "@/lib/request/types";
import {
  change,
  click,
  getByRole,
  hasText,
  landedOn,
  renderPage,
  unmountPage,
} from "./helpers/memoryRouter";

type Head = { meta: { title?: string }[]; links?: unknown[] };
const headOf = (route: AnyRoute) => (route.options.head as () => Head)();

const brief: Brief = {
  product: "laptop",
  usedFor: "coding",
  budget: null,
  region: "IN",
  mustHaves: ["16 GB RAM"],
  exclusions: [],
  source: "model",
};

describe("the home page", () => {
  const plainMatchMedia = window.matchMedia;
  beforeEach(() => {
    // Reduced motion: every typed line shows whole at once, and no observer is needed.
    window.matchMedia = ((query: string) => ({
      ...plainMatchMedia(query),
      matches: query.includes("prefers-reduced-motion"),
    })) as typeof window.matchMedia;
  });
  afterEach(() => {
    window.matchMedia = plainMatchMedia;
    unmountPage();
  });

  const open = () => renderPage(HomeRoute, { path: "/", url: "/" });

  it("names itself in the browser tab and loads the hero's fonts", () => {
    const head = headOf(HomeRoute);
    expect(head.meta).toContainEqual({
      title: "ShopSense — Find the right product, with evidence",
    });
    expect(head.links?.length).toBeGreaterThan(0);
  });

  it("says what ShopSense does, what it reads, and how it works, step by step", async () => {
    await open();
    expect(hasText(/^Find the right product,\s*with evidence\.$/)).toBe(true);
    expect(hasText(/ShopSense checks products against what you need/)).toBe(true);
    expect(getByRole("heading", "What ShopSense reads for you")).toBeTruthy();
    expect(hasText("RTINGS")).toBe(true);
    for (const step of ["STEP 01", "STEP 02", "STEP 03"]) expect(hasText(step)).toBe(true);
    expect(hasText(/Better research\. Clearer decisions\./)).toBe(true);
    expect(hasText(/^Choose with confidence$/)).toBe(true);
    expect(getByRole("heading", "Every fact comes with its receipt")).toBeTruthy();
    expect(
      getByRole(
        "img",
        "An illustration: a battery life value, with the quote and the source behind it",
      ),
    ).toBeTruthy();
    expect(getByRole("link", "Start researching").getAttribute("href")).toBe("#start");
    expect(getByRole("link", "See how it works").getAttribute("href")).toBe("#how");
  });

  it("starts a search from its box, carrying the request in history state, never in the address", async () => {
    const { router } = await open();
    await change(document.getElementById("research-query") as HTMLTextAreaElement, "a quiet fan");
    await click(getByRole("button", "Start my research"));
    expect(await landedOn()).toBe("/research");
    expect(router.state.location.searchStr).toBe("");
    expect(router.state.location.state.request).toBe("a quiet fan");
  });
});

describe("the older /criteria link", () => {
  afterEach(() => {
    unmountPage();
    sessionStorage.clear();
  });

  const open = () => renderPage(CriteriaRoute, { path: "/criteria", url: "/criteria" });

  it("names itself in the browser tab", () => {
    expect(headOf(CriteriaRoute).meta).toContainEqual({
      title: "Continue your search — ShopSense",
    });
  });

  it("starts a session for the confirmed brief and opens its criteria page, in place of this one", async () => {
    sessionStorage.setItem(CONFIRMED_KEY, JSON.stringify(brief));
    const { router } = await open();
    const at = await landedOn();
    const sessionId = /^\/s\/(sess_[0-9a-f]{24})\/criteria$/.exec(at)?.[1];
    expect(sessionId).toBeDefined();
    expect(loadSession(sessionId!)?.brief).toEqual(brief);
    expect(router.history.length).toBe(1); // replaced, so Back doesn't return here
  });

  it("keeps the backend's session when the brief came with one (live mode)", async () => {
    sessionStorage.setItem(CONFIRMED_KEY, JSON.stringify(brief));
    sessionStorage.setItem(CONFIRMED_SESSION_KEY, "sess_0123456789abcdef01234567");
    await open();
    expect(await landedOn()).toBe("/s/sess_0123456789abcdef01234567/criteria");
    expect(loadSession("sess_0123456789abcdef01234567")?.brief).toEqual(brief);
  });

  it("says there is no brief yet, and links to the request page, when none was confirmed", async () => {
    await open();
    expect(getByRole("heading", "No brief yet")).toBeTruthy();
    expect(hasText("Tell us what you're shopping for first.")).toBe(true);
    expect(getByRole("link", "Describe what you need").getAttribute("href")).toBe("/research");
  });

  it("says there is no brief yet when the saved brief can't be read", async () => {
    sessionStorage.setItem(CONFIRMED_KEY, "{not json");
    await open();
    expect(getByRole("heading", "No brief yet")).toBeTruthy();
    expect(await landedOn()).toBe(""); // it stays on this page
  });
});
