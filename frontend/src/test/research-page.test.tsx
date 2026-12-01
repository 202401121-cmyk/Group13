/**
 * The request page (/research, step 1 of 3), drawn by its route module in a real router (US-32). The request
 * service is a stand-in whose answers the test gives: the page must read a request, ask the one follow-up, offer
 * examples, show a failure with Retry, let the shopper edit and confirm the brief, keep its state across a reload of
 * the tab, and read a request handed over from the home page once, without it ever reaching the address.
 */
import type { AnyRoute } from "@tanstack/react-router";
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Route } from "@/routes/research";
import { ApiError } from "@/lib/api/client";
import type { RequestState } from "@/lib/request/reducer";
import type { Brief, UnderstandResponse } from "@/lib/request/types";
import { CONFIRMED_KEY, CONFIRMED_SESSION_KEY, loadSession } from "@/lib/session/store";
import {
  change,
  click,
  getByRole,
  hasText,
  landedOn,
  queryByRole,
  renderPage,
  settle,
  unmountPage,
} from "./helpers/memoryRouter";

const service = vi.hoisted(() => ({ understand: vi.fn(), saveBrief: vi.fn() }));
vi.mock("@/lib/request/service", () => ({ getRequestService: () => service }));

const STORAGE_KEY = "shopsense.request.v1";
const SESSION_ID = "sess_0123456789abcdef01234567";
const brief: Brief = {
  product: "Laptop",
  usedFor: "coding",
  budget: null,
  region: "IN",
  mustHaves: [],
  exclusions: [],
  source: "model",
};
const understood = (extra: Partial<UnderstandResponse> = {}): UnderstandResponse =>
  ({ kind: "understood", brief, ...extra }) as UnderstandResponse;

const plainFrame = window.requestAnimationFrame;
beforeEach(() => {
  window.requestAnimationFrame = (cb: FrameRequestCallback) =>
    window.setTimeout(() => cb(performance.now()), 0);
});
afterEach(() => {
  unmountPage();
  vi.restoreAllMocks();
  service.understand.mockReset();
  service.saveBrief.mockReset();
  sessionStorage.clear();
  window.requestAnimationFrame = plainFrame;
});

const open = (state?: Record<string, unknown>) =>
  renderPage(Route as AnyRoute, {
    path: "/research",
    url: "/research",
    ...(state ? { state } : {}),
  });
const requestBox = () => document.getElementById("request-text") as HTMLTextAreaElement;
const announced = () => document.querySelector("p.sr-only[aria-live='polite']")?.textContent ?? "";
const saved = () =>
  JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "null") as Partial<RequestState>;
const restore = (state: Partial<RequestState>) =>
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(state));

async function ask(text: string) {
  await change(requestBox(), text);
  await click(getByRole("button", "Continue"));
}

describe("the request page", () => {
  it("names itself in the browser tab and loads the rupee font", () => {
    const head = (Route.options.head as () => { meta: object[]; links: object[] })();
    expect(head.meta).toContainEqual({ title: "What are you shopping for? — ShopSense" });
    expect(head.links.length).toBeGreaterThan(0);
  });

  it("starts with an empty request box and an empty brief, announcing nothing", async () => {
    await open();
    expect(getByRole("heading", "What are you shopping for?")).toBeTruthy();
    expect(requestBox().value).toBe("");
    expect(hasText("Nothing yet. Details appear here as we understand your request.")).toBe(true);
    expect(announced()).toBe("");
    expect(saved()).toMatchObject({ status: "idle", text: "" });
  });

  it("reads a request, says so while it reads, then shows what it understood", async () => {
    let answer!: (r: UnderstandResponse) => void;
    service.understand.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    await open();
    await ask("  laptop for coding  ");
    expect(service.understand).toHaveBeenCalledWith({ text: "laptop for coding" });
    expect(getByRole("status", /Reading your request/)).toBeTruthy();
    expect(hasText('"laptop for coding"')).toBe(true);
    expect(announced()).toBe("Reading your request.");
    answer(understood());
    await settle();
    expect(getByRole("heading", "Here's what we understood")).toBeTruthy();
    expect(announced()).toBe("Here's what we understood.");
    expect(saved()).toMatchObject({ status: "understood", brief });
  });

  it("refuses an empty request with a sentence, and sends nothing", async () => {
    await open();
    await ask("   ");
    expect(getByRole("alert").textContent).toContain("Type what you're looking for first.");
    expect(service.understand).not.toHaveBeenCalled();
  });

  it("asks the one follow-up, and sends the answer with the backend's session", async () => {
    service.understand
      .mockResolvedValueOnce({
        kind: "follow-up",
        followUp: { question: "Which kind of product?", options: ["Laptop", "Tablet"] },
        sessionId: SESSION_ID,
      })
      .mockResolvedValueOnce(understood());
    await open();
    await ask("something for coding");
    expect(getByRole("heading", "Which kind of product?")).toBeTruthy();
    expect(announced()).toBe("We need one more detail.");
    await click(getByRole("button", "Laptop"));
    expect(service.understand).toHaveBeenLastCalledWith({
      text: "something for coding",
      clarification: "Laptop",
      sessionId: SESSION_ID,
    });
    expect(getByRole("heading", "Here's what we understood")).toBeTruthy();
  });

  it("sends a follow-up answer with no session when the backend gave none", async () => {
    service.understand
      .mockResolvedValueOnce({
        kind: "follow-up",
        followUp: { question: "Which kind of product?", options: ["Laptop"] },
      })
      .mockResolvedValueOnce(understood());
    await open();
    await ask("something for coding");
    await click(getByRole("button", "Laptop"));
    expect(service.understand).toHaveBeenLastCalledWith({
      text: "something for coding",
      clarification: "Laptop",
    });
  });

  it("goes back to the request from the follow-up", async () => {
    service.understand.mockResolvedValueOnce({
      kind: "follow-up",
      followUp: { question: "Which kind of product?", options: ["Laptop"] },
    });
    await open();
    await ask("something for coding");
    await click(getByRole("button", "Change my request instead"));
    expect(requestBox().value).toBe("something for coding");
  });

  it("offers examples when it can't tell the product, and one fills the box", async () => {
    service.understand.mockResolvedValueOnce({ kind: "examples" });
    await open();
    await ask("something nice");
    expect(getByRole("heading", "We couldn't tell what kind of product you mean")).toBeTruthy();
    expect(announced()).toBe("We couldn't tell what kind of product you mean.");
    await click(getByRole("button", "Pram for a newborn"));
    expect(requestBox().value).toBe("Pram for a newborn");
    expect(document.activeElement).toBe(requestBox());
    expect(requestBox().selectionStart).toBe("Pram for a newborn".length);
  });

  it("goes back to the shopper's own words from the examples", async () => {
    service.understand.mockResolvedValueOnce({ kind: "examples" });
    await open();
    await ask("something nice");
    await click(getByRole("button", "Describe it in my own words"));
    expect(requestBox().value).toBe("something nice");
    expect(document.activeElement).toBe(requestBox());
  });

  it("fills the box from an example chip before anything is sent", async () => {
    await open();
    await click(getByRole("button", "Earbuds for the gym under ₹3,000"));
    expect(requestBox().value).toBe("Earbuds for the gym under ₹3,000");
    expect(service.understand).not.toHaveBeenCalled();
  });

  it("picking an example just before leaving the page focuses nothing, and doesn't fail", async () => {
    await open();
    const chip = getByRole("button", "Pram for a newborn");
    act(() => chip.click());
    unmountPage(); // the box is gone before the next frame
    await settle();
    expect(document.activeElement).toBe(document.body);
  });

  it("shows why a request failed, and Retry sends it again", async () => {
    service.understand
      .mockRejectedValueOnce(new Error("We couldn't reach ShopSense."))
      .mockResolvedValueOnce(understood());
    await open();
    await ask("laptop for coding");
    expect(getByRole("alert").textContent).toContain("We couldn't reach ShopSense.");
    expect(announced()).toBe("Something went wrong. You can retry.");
    await click(getByRole("button", "Retry"));
    expect(service.understand).toHaveBeenCalledTimes(2);
    expect(getByRole("heading", "Here's what we understood")).toBeTruthy();
  });

  it("has a plain sentence for a failure that isn't an Error, and Edit request goes back", async () => {
    service.understand.mockRejectedValueOnce("offline");
    await open();
    await ask("laptop for coding");
    expect(getByRole("alert").textContent).toContain("Please try again.");
    await click(getByRole("button", "Edit request"));
    expect(requestBox().value).toBe("laptop for coding");
  });

  it("ignores an answer that arrives after the shopper has left", async () => {
    let answer!: (r: UnderstandResponse) => void;
    service.understand.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    await open();
    await ask("laptop for coding");
    unmountPage();
    answer(understood());
    await settle();
    expect(document.body.textContent).toBe("");
  });
});

describe("the brief it understood", () => {
  beforeEach(() => service.understand.mockResolvedValue(understood({ sessionId: SESSION_ID })));

  async function openUnderstood() {
    await open();
    await ask("laptop for coding");
  }

  it("saves an edit and shows the saved brief", async () => {
    service.saveBrief.mockImplementation(async (b: Brief) => ({ ...b, product: "Gaming laptop" }));
    await openUnderstood();
    await click(getByRole("button", "Edit product"));
    await change(document.getElementById("edit-product") as HTMLInputElement, "Gaming laptop");
    await click(getByRole("button", "Save"));
    expect(service.saveBrief).toHaveBeenCalledWith(
      { ...brief, product: "Gaming laptop" },
      { sessionId: SESSION_ID, previous: brief },
    );
    expect(hasText("Gaming laptop")).toBe(true);
    expect(queryByRole("button", "Save")).toBeNull();
  });

  it("shows the service's own words when it can't save an edit", async () => {
    service.saveBrief.mockRejectedValue(new ApiError("invalid", "We can't change the region yet."));
    await openUnderstood();
    await click(getByRole("button", "Edit product"));
    await click(getByRole("button", "Save"));
    expect(getByRole("alert").textContent).toContain("We can't change the region yet.");
  });

  it("asks to try again when saving fails for any other reason", async () => {
    service.saveBrief.mockRejectedValue(new Error("socket closed"));
    await openUnderstood();
    await click(getByRole("button", "Edit product"));
    await click(getByRole("button", "Save"));
    expect(getByRole("alert").textContent).toContain("We couldn't save that. Try again.");
  });

  it("Cancel closes the editor", async () => {
    await openUnderstood();
    await click(getByRole("button", "Edit product"));
    await click(getByRole("button", "Cancel"));
    expect(queryByRole("button", "Save")).toBeNull();
    expect(service.saveBrief).not.toHaveBeenCalled();
  });

  it("Looks right keeps the backend's session and opens the criteria page", async () => {
    await openUnderstood();
    await click(getByRole("button", "Looks right"));
    expect(await landedOn()).toBe(`/s/${SESSION_ID}/criteria`);
    expect(JSON.parse(sessionStorage.getItem(CONFIRMED_KEY) ?? "null")).toEqual(brief);
    expect(sessionStorage.getItem(CONFIRMED_SESSION_KEY)).toBe(SESSION_ID);
    expect(loadSession(SESSION_ID)?.brief).toEqual(brief);
  });

  it("Looks right makes a session in the backend's format when there is none (mock mode)", async () => {
    service.understand.mockResolvedValue(understood());
    await openUnderstood();
    await click(getByRole("button", "Looks right"));
    const at = await landedOn();
    const sessionId = /^\/s\/(sess_[0-9a-f]{24})\/criteria$/.exec(at)?.[1];
    expect(loadSession(sessionId!)?.brief).toEqual(brief);
    expect(sessionStorage.getItem(CONFIRMED_SESSION_KEY)).toBeNull();
  });

  it("Start over empties the page and the saved state, with focus in the box", async () => {
    await openUnderstood();
    await click(getByRole("button", "Start over"));
    expect(requestBox().value).toBe("");
    expect(document.activeElement).toBe(requestBox());
    expect(saved()).toMatchObject({ status: "idle", text: "", brief: null });
  });
});

describe("the page's state across a reload of the tab", () => {
  it("comes back as it was left", async () => {
    restore({ status: "understood", text: "laptop for coding", brief, submitted: "laptop" });
    await open();
    expect(getByRole("heading", "Here's what we understood")).toBeTruthy();
  });

  it("comes back as a follow-up, echoing the typed words when nothing was sent", async () => {
    restore({
      status: "follow-up",
      text: "something for coding",
      submitted: null,
      followUp: { question: "Which kind of product?", options: ["Laptop"] },
    });
    await open();
    expect(getByRole("heading", "Which kind of product?")).toBeTruthy();
    expect(hasText('"something for coding"')).toBe(true);
  });

  it("shows a failure saved without words in plain words", async () => {
    restore({ status: "error", text: "laptop", submitted: null, error: null });
    await open();
    expect(getByRole("alert").textContent).toContain("Please try again.");
    expect(hasText('"laptop"')).toBe(true);
  });

  it("echoes the typed words while reading a request saved mid-way", async () => {
    service.understand.mockReturnValue(new Promise(() => {}));
    restore({ status: "submitting", text: "laptop", submitted: null });
    await open();
    expect(getByRole("status", /Reading your request/)).toBeTruthy();
    expect(hasText('"laptop"')).toBe(true);
    expect(service.understand).not.toHaveBeenCalled(); // nothing was pending
  });

  it("starts fresh, and forgets the saved state, when it can't be read", async () => {
    sessionStorage.setItem(STORAGE_KEY, "{not json");
    const removed = vi.spyOn(Storage.prototype, "removeItem");
    await open();
    expect(removed).toHaveBeenCalledWith(STORAGE_KEY);
    expect(requestBox().value).toBe("");
  });

  it("still works when the tab can't store anything", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    service.understand.mockResolvedValue(understood());
    await open();
    await ask("laptop for coding");
    expect(getByRole("heading", "Here's what we understood")).toBeTruthy();
  });
});

describe("a request from the home page", () => {
  it("is read at once, then cleared from history so a reload doesn't send it again", async () => {
    service.understand.mockResolvedValue(understood());
    const { router } = await open({ request: "a quiet fan", from: "home" });
    expect(service.understand).toHaveBeenCalledOnce();
    expect(service.understand).toHaveBeenCalledWith({ text: "a quiet fan" });
    expect(getByRole("heading", "Here's what we understood")).toBeTruthy();
    expect(router.state.location.state.request).toBeUndefined();
    expect((router.state.location.state as unknown as Record<string, unknown>)["from"]).toBe(
      "home",
    );
    expect(router.state.location.searchStr).toBe("");
  });
});
