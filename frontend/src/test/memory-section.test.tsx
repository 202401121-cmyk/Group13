/**
 * US-11 "What we remember" and the account delete, through the real components rendered with React itself, on the
 * mock service with every call recorded. Undo restores an item without a call; Forget sends exactly one call after 5
 * seconds, or at once when the page is left; a 404 refreshes the list; a 503 offers to try again; the export is a
 * .json file with no embedding; and the delete dialog refuses anything but "delete" without a call.
 */
import { act, useState, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { EMPTY_MEMORY, MemorySection } from "@/components/account/MemorySection";
import DeleteAccountDialog, {
  DELETED_PATH,
  TYPE_DELETE,
} from "@/components/account/DeleteAccountDialog";
import {
  DELETED_KEY,
  EXPORT_FILE,
  MEMORY_MESSAGES,
  MemoryError,
  UNDO_MS,
  type MemoryService,
  type RememberedItem,
} from "@/lib/account/memory";
import {
  createMockMemoryService,
  MOCK_DELETE_UNFINISHED,
  MOCK_MEMORY_KEY,
  MOCK_NOTE,
} from "@/lib/account/memoryMock";
import { setMemoryServiceForTests } from "@/lib/account/memoryService";
import { setAuthServiceForTests } from "@/lib/auth/service";
import type { AuthService, AuthState } from "@/lib/auth/types";

const USER = "a0000000-0000-4000-8000-00000000000a";

interface Spy extends MemoryService {
  calls: { name: string; args: unknown[] }[];
  failNext(e: Error): void;
}

/** The mock service, recording every call; it can fail the next one. */
function spy(): Spy {
  const mock = createMockMemoryService(0);
  const calls: Spy["calls"] = [];
  let failure: Error | null = null;
  const record =
    <A extends unknown[], R>(name: string, run: (...args: A) => Promise<R>) =>
    async (...args: A): Promise<R> => {
      calls.push({ name, args });
      if (failure) {
        const e = failure;
        failure = null;
        throw e;
      }
      return run(...args);
    };
  const spied: Spy = {
    isMock: true,
    calls,
    failNext: (e) => {
      failure = e;
    },
    list: record("list", () => mock.list()),
    edit: record("edit", (id: string, edit) => mock.edit(id, edit)),
    forget: record("forget", (id: string) => mock.forget(id)),
    // Holding reads the sign-in only, nothing is sent; the held forget is sent through forget(), or noted as sent
    // as the page goes.
    holdForget: (id: string) => {
      calls.push({ name: "holdForget", args: [id] });
      return {
        send: () => spied.forget(id),
        sendAsPageGoes: () => {
          calls.push({ name: "sendAsPageGoes", args: [id] });
        },
      };
    },
    forgetAll: record("forgetAll", () => mock.forgetAll()),
    download: record("download", () => mock.download()),
    deleteAccount: record("deleteAccount", (typed: string) => mock.deleteAccount(typed)),
  };
  return spied;
}

function fakeAuth() {
  const signedOut: string[] = [];
  let dropped = 0;
  const state: AuthState = {
    status: "signedIn",
    user: { id: USER, name: "Asha", email: null, since: null },
  };
  const auth: AuthService = {
    isMock: true,
    current: () => state,
    subscribe: () => () => {},
    start: () => {},
    signIn: async () => {},
    signOut: async (then) => {
      signedOut.push(then);
    },
    accessToken: async () => "t",
    refreshedToken: async () => "t",
    dropSession: async () => {
      dropped++;
    },
  };
  return { auth, signedOut, dropped: () => dropped };
}

let root: Root | null = null;
let service: Spy;

beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  sessionStorage.clear();
  service = spy();
  setMemoryServiceForTests(service);
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
  setMemoryServiceForTests(null);
  setAuthServiceForTests(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

/** Lets every timer and promise due within `ms` run, inside React's act. */
async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
    // A call's answer comes through several promises and the mock's own 0 ms wait: let each settle.
    for (let i = 0; i < 5; i++) await vi.advanceTimersByTimeAsync(0);
  });
}

/** Lets a call's answer arrive: a few short steps of time, for what the answer sets off in turn. */
async function settle() {
  for (let i = 0; i < 5; i++) await tick(20);
}

/** A Blob's text: jsdom's Blob has no text(), so through a FileReader, on real timers. */
function readBlob(blob: Blob): Promise<string> {
  vi.useRealTimers();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error ?? new Error("unreadable"));
    reader.readAsText(blob);
  });
}

async function render(element: ReactElement) {
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  act(() => root!.render(element));
  await tick();
}

const showSection = () => render(<MemorySection userId={USER} />);
const rows = () => [
  ...document.querySelectorAll<HTMLLIElement>('ul[aria-labelledby="memory-title"] > li'),
];
const texts = () => rows().map((li) => li.querySelector("p")?.textContent ?? "");

function button(name: string | RegExp, within: ParentNode = document): HTMLButtonElement {
  const found = [...within.querySelectorAll("button")].find((b) => {
    const label = b.getAttribute("aria-label") ?? b.textContent ?? "";
    return typeof name === "string" ? label.trim() === name : name.test(label);
  });
  if (!found) throw new Error(`no button ${String(name)}`);
  return found;
}

function click(el: HTMLElement) {
  act(() => el.click());
}

/** Types into a field as a person would, so React sees the change. */
function type(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  act(() => {
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function submit(form: HTMLFormElement) {
  act(() => {
    form.requestSubmit();
  });
}

const calls = (name: string) => service.calls.filter((c) => c.name === name);

describe("the list", () => {
  it("shows each item in plain words with its category, kind and weight", async () => {
    await showSection();
    expect(texts()).toContain("Battery life: high importance");
    const battery = rows().find((li) => li.textContent?.includes("Battery life: high importance"))!;
    expect(battery.textContent).toContain("Priority");
    expect(battery.textContent).toContain("Laptop");
    expect(battery.textContent).toContain("Weight 8 of 10");
    const brand = rows().find((li) => li.textContent?.includes("Leave out: Zenith"))!;
    expect(brand.textContent).toContain("Every search");
    const off = rows().find((li) => li.textContent?.includes("IPX4"))!;
    expect(off.textContent).toContain("Switched off");
  });

  it("says plainly when nothing is remembered yet", async () => {
    sessionStorage.setItem(MOCK_MEMORY_KEY, "empty");
    service = spy();
    setMemoryServiceForTests(service);
    await showSection();
    expect(document.body.textContent).toContain(EMPTY_MEMORY);
    expect(() => button("Forget everything")).toThrow();
  });

  it("a 503 says the memory is unavailable right now, and Try again works", async () => {
    service.failNext(new MemoryError("unavailable"));
    await showSection();
    expect(document.querySelector('[role="alert"]')?.textContent).toContain(
      MEMORY_MESSAGES.unavailable,
    );
    click(button("Try again"));
    await tick();
    expect(rows().length).toBeGreaterThan(0);
    expect(calls("list")).toHaveLength(2);
  });

  it("Try again keeps focus on the section while the list loads", async () => {
    service.failNext(new MemoryError("unavailable"));
    await showSection();
    const again = button("Try again");
    again.focus();
    click(again);
    expect(document.activeElement?.id).toBe("memory-title");
    await tick();
    expect(rows().length).toBeGreaterThan(0);
  });

  it("a sign-in the backend no longer accepts signs the shopper out here", async () => {
    const { auth, dropped } = fakeAuth();
    setAuthServiceForTests(auth);
    service.failNext(new MemoryError("signedOut"));
    await showSection();
    expect(dropped()).toBe(1);
  });
});

describe("forget, with 5 seconds to undo", () => {
  it("Undo restores the item without a call", async () => {
    await showSection();
    const before = texts();
    click(button('Forget "Battery life: high importance"'));
    expect(texts()).not.toContain("Battery life: high importance");
    expect(document.body.textContent).toContain("Forgotten: Battery life: high importance");
    await tick(UNDO_MS - 1);
    click(button('Undo: keep "Battery life: high importance"'));
    await tick(UNDO_MS * 2);
    expect(texts()).toEqual(before);
    expect(calls("forget")).toEqual([]);
    expect(document.querySelector('[role="status"]')?.textContent).toBe(
      "Kept: Battery life: high importance",
    );
  });

  it("sends exactly one call when the 5 seconds are up, and the item is gone", async () => {
    await showSection();
    click(button('Forget "Battery life: high importance"'));
    await tick(UNDO_MS - 1);
    expect(calls("forget")).toEqual([]);
    await tick(1);
    await settle();
    expect(calls("forget")).toHaveLength(1);
    expect(texts()).not.toContain("Battery life: high importance");
    expect(() => button(/^Undo/)).toThrow();
    expect(document.querySelector('[role="status"]')?.textContent).toBe(
      "Forgotten: Battery life: high importance",
    );
  });

  it("leaving the page within the 5 seconds still forgets, with the sign-in read when Forget was pressed", async () => {
    await showSection();
    click(button('Forget "Battery life: high importance"'));
    expect(calls("holdForget")).toHaveLength(1);
    act(() => root?.unmount());
    root = null;
    expect(calls("sendAsPageGoes")).toHaveLength(1);
    await tick(UNDO_MS * 2);
    expect(calls("forget")).toEqual([]); // sent once, as the page went: the timer never sends it again
  });

  it("a page going away (pagehide) sends it too, and a kept item is never sent", async () => {
    await showSection();
    click(button('Forget "Battery life: high importance"'));
    click(button('Undo: keep "Battery life: high importance"'));
    click(button('Forget "Light enough to carry to college every day"'));
    act(() => {
      window.dispatchEvent(new Event("pagehide"));
    });
    expect(calls("sendAsPageGoes").map((c) => c.args[0])).toHaveLength(1);
    act(() => root?.unmount());
    root = null;
    expect(calls("sendAsPageGoes")).toHaveLength(1);
  });

  it("a 404 on a waiting forget leaves another item's open form as it was", async () => {
    sessionStorage.setItem(MOCK_MEMORY_KEY, "gone");
    service = spy();
    setMemoryServiceForTests(service);
    await showSection();
    const newest = texts()[0]!;
    click(button(`Forget "${newest}"`));
    click(button('Change "Light enough to carry to college every day"'));
    const words = document.querySelector<HTMLInputElement>('form input[type="text"]')!;
    type(words, "Half my typing");
    await tick(UNDO_MS);
    await settle();
    expect(document.querySelector('[role="alert"]')?.textContent).toBe(MEMORY_MESSAGES.notFound);
    expect(document.querySelector<HTMLInputElement>('form input[type="text"]')?.value).toBe(
      "Half my typing",
    );
  });

  it("Forget everything that fails changes nothing, and the forgets waiting for Undo wait again", async () => {
    await act(async () => {
      await import("@/components/account/ForgetAllDialog"); // the lazy dialog, ready before it is opened
    });
    await showSection();
    const before = texts();
    click(button('Forget "Battery life: high importance"'));
    click(button("Forget everything"));
    await settle();
    service.failNext(new MemoryError("unavailable"));
    const confirm = [
      ...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button'),
    ].find((b) => b.textContent?.trim() === "Forget everything")!;
    click(confirm);
    await settle();
    expect(document.querySelector('[role="alert"]')?.textContent).toContain(
      "We couldn't forget everything. Nothing was changed.",
    );
    expect(texts()).toEqual(before.filter((t) => t !== "Battery life: high importance"));
    expect(button('Undo: keep "Battery life: high importance"')).toBeTruthy();
    await tick(UNDO_MS);
    await settle();
    expect(calls("forget")).toHaveLength(1); // the waiting forget went after all
  });

  it("a preference already gone (404) refreshes the list and says why", async () => {
    sessionStorage.setItem(MOCK_MEMORY_KEY, "gone");
    service = spy();
    setMemoryServiceForTests(service);
    await showSection();
    const newest = texts()[0]!;
    click(button(`Forget "${newest}"`));
    await tick(UNDO_MS);
    await settle();
    expect(document.querySelector('[role="alert"]')?.textContent).toBe(MEMORY_MESSAGES.notFound);
    expect(calls("list")).toHaveLength(2);
    expect(texts()).not.toContain(newest);
  });

  it("any other failure puts the item back and says so", async () => {
    await showSection();
    service.failNext(new MemoryError("unavailable"));
    click(button('Forget "Battery life: high importance"'));
    await tick(UNDO_MS);
    await tick();
    expect(texts()).toContain("Battery life: high importance");
    expect(document.querySelector('[role="alert"]')?.textContent).toContain(
      `We couldn't forget "Battery life: high importance".`,
    );
  });
});

describe("change", () => {
  const form = () => document.querySelector<HTMLFormElement>("form")!;
  const weightBox = () => form().querySelector<HTMLInputElement>('input[type="number"]')!;
  const wordsBox = () => form().querySelector<HTMLInputElement>('input[type="text"]')!;

  it("a priority's weight, in a number box: only the weight is sent, and the app's own words follow it", async () => {
    await showSection();
    click(button('Change "Battery life: high importance"'));
    expect(weightBox().value).toBe("8");
    type(weightBox(), "5");
    submit(form());
    await tick();
    expect(calls("edit")[0]!.args).toEqual([expect.any(String), { weight: 5 }]);
    expect(texts()).toContain("Battery life: medium importance");
    expect(document.querySelector("form")).toBeNull();
  });

  it("refuses a weight outside 0 to 10 and empty words, without a call", async () => {
    await showSection();
    click(button('Change "Battery life: high importance"'));
    type(weightBox(), "11");
    submit(form());
    expect(form().textContent).toContain("Use a number from 0 to 10.");
    type(weightBox(), "4");
    type(wordsBox(), "   ");
    submit(form());
    expect(form().textContent).toContain("Use 1 to 200 characters.");
    expect(calls("edit")).toEqual([]);
  });

  it("Escape closes the form without a call", async () => {
    await showSection();
    click(button('Change "Battery life: high importance"'));
    type(weightBox(), "2");
    act(() => {
      weightBox().dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    });
    expect(document.querySelector("form")).toBeNull();
    expect(calls("edit")).toEqual([]);
  });

  it("new words that couldn't be matched yet show the backend's note", async () => {
    sessionStorage.setItem(MOCK_MEMORY_KEY, "unmatched");
    service = spy();
    setMemoryServiceForTests(service);
    await showSection();
    click(button('Change "Battery life: high importance"'));
    type(wordsBox(), "Lasts a whole day");
    submit(form());
    await tick();
    expect(calls("edit")[0]!.args[1]).toEqual({ text: "Lasts a whole day" });
    expect(document.body.textContent).toContain(MOCK_NOTE);
  });

  it("a preference changed meanwhile (409) refreshes the list and says why", async () => {
    sessionStorage.setItem(MOCK_MEMORY_KEY, "changed");
    service = spy();
    setMemoryServiceForTests(service);
    await showSection();
    click(button('Change "Battery life: high importance"'));
    type(weightBox(), "3");
    submit(form());
    await tick();
    expect(document.querySelector('[role="alert"]')?.textContent).toBe(MEMORY_MESSAGES.changed);
    expect(calls("list")).toHaveLength(2);
    expect(document.querySelector("form")).toBeNull();
  });

  it("a switch that fails says so, and the must-have stays as it was", async () => {
    await showSection();
    service.failNext(new MemoryError("unavailable"));
    click(button('Switch off "Must have: at least 16 GB RAM"'));
    expect(button('Saving… "Must have: at least 16 GB RAM"').textContent).toBe("Saving…");
    await tick();
    expect(document.querySelector('[role="alert"]')?.textContent).toBe(
      `We couldn't switch off "Must have: at least 16 GB RAM". ${MEMORY_MESSAGES.unavailable}`,
    );
    expect(button('Switch off "Must have: at least 16 GB RAM"')).toBeTruthy();
  });

  it("a preference gone while it was edited (404) closes the form and refreshes the list", async () => {
    await showSection();
    click(button('Change "Battery life: high importance"'));
    type(weightBox(), "4");
    service.failNext(new MemoryError("notFound"));
    submit(form());
    await tick();
    expect(document.querySelector('[role="alert"]')?.textContent).toBe(MEMORY_MESSAGES.notFound);
    expect(document.querySelector("form")).toBeNull();
    expect(calls("list")).toHaveLength(2);
  });

  it("switches a must-have off and on", async () => {
    await showSection();
    click(button('Switch off "Must have: at least 16 GB RAM"'));
    await tick();
    expect(calls("edit")[0]!.args[1]).toEqual({ active: false });
    click(button('Switch on "Must have: at least 16 GB RAM"'));
    await tick();
    expect(calls("edit")[1]!.args[1]).toEqual({ active: true });
  });
});

describe("Download my data", () => {
  it("saves shopsense-memory.json, holding no embedding", async () => {
    let saved: Blob | null = null;
    let name = "";
    vi.spyOn(URL, "createObjectURL").mockImplementation((blob) => {
      saved = blob as Blob;
      return "blob:memory";
    });
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      name = this.download;
    });
    await showSection();
    click(button("Download my data"));
    await tick();
    expect(name).toBe(EXPORT_FILE);
    const text = await readBlob((saved as Blob | null)!);
    const file = JSON.parse(text) as { items: unknown[] };
    expect(file.items.length).toBe(rows().length);
    expect(text).not.toMatch(/embedding|user_id|email/);
  });

  it("sends a forget still waiting for its Undo first, so the file holds what is still remembered", async () => {
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:memory");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await showSection();
    click(button('Forget "Battery life: high importance"'));
    click(button("Download my data"));
    await tick();
    expect(service.calls.map((c) => c.name)).toEqual(["list", "holdForget", "forget", "download"]);
  });
});

describe("the delete dialog", () => {
  async function openDialog() {
    const auth = fakeAuth();
    setAuthServiceForTests(auth.auth);
    await render(<DeleteAccountDialog onClose={() => {}} />);
    const box = document.querySelector<HTMLInputElement>("#confirm-delete")!;
    const form = box.closest("form")!;
    return { auth, box, form };
  }

  it("lists exactly what goes", async () => {
    await openDialog();
    const dialog = document.querySelector('[role="alertdialog"]')!;
    for (const what of [
      "every request and search saved with your account",
      "everything ShopSense remembers",
      "your profile",
      "your sign-in",
    ])
      expect(dialog.textContent).toContain(what);
  });

  it.each(["", "delet", "remove", "deleted", "yes delete"])(
    "refuses %j without a call",
    async (word) => {
      const { box, form } = await openDialog();
      type(box, word);
      submit(form);
      await tick();
      expect(document.querySelector("#confirm-delete-problem")?.textContent).toBe(TYPE_DELETE);
      expect(box.getAttribute("aria-invalid")).toBe("true");
      expect(calls("deleteAccount")).toEqual([]);
    },
  );

  it("deletes with the word, then signs out to the confirmation page", async () => {
    const { auth, box, form } = await openDialog();
    type(box, "delete");
    submit(form);
    await tick();
    expect(calls("deleteAccount")).toHaveLength(1);
    expect(auth.signedOut).toEqual([DELETED_PATH]);
    expect(sessionStorage.getItem(DELETED_KEY)).toBe("1"); // the confirmation page says "deleted" only then
  });

  it("when the deletion isn't confirmed yet, asking again finishes it", async () => {
    sessionStorage.setItem(MOCK_MEMORY_KEY, "delete-unfinished");
    service = spy();
    setMemoryServiceForTests(service);
    const { auth, box, form } = await openDialog();
    type(box, "delete");
    submit(form);
    await tick();
    expect(document.querySelector("#confirm-delete-problem")?.textContent).toBe(
      MOCK_DELETE_UNFINISHED,
    );
    expect(sessionStorage.getItem(DELETED_KEY)).toBeNull();
    submit(form);
    await tick();
    expect(auth.signedOut).toEqual([DELETED_PATH]);
  });

  it("says why when the backend can't delete it, and stays open, signed in", async () => {
    sessionStorage.setItem(MOCK_MEMORY_KEY, "delete-fails");
    service = spy();
    setMemoryServiceForTests(service);
    const { auth, box, form } = await openDialog();
    type(box, "delete");
    submit(form);
    await tick();
    expect(document.querySelector("#confirm-delete-problem")?.textContent).toContain(
      "We couldn't delete your account just now.",
    );
    expect(auth.signedOut).toEqual([]);
    expect(document.querySelector('[role="alertdialog"]')).not.toBeNull();
  });
});

type Method = "list" | "edit" | "forget" | "forgetAll" | "download" | "deleteAccount";

/**
 * The next call of `name` waits until the test lets it go on to the service, or fails it. With `answer`, letting it
 * go answers that instead, as a backend would that has already done it.
 */
function holdNext(name: Method, answer?: { value: unknown }) {
  const methods = service as unknown as Record<Method, (...args: unknown[]) => Promise<unknown>>;
  const original = methods[name];
  let release!: () => void;
  let fail!: (e: Error) => void;
  const ready = new Promise<void>((resolve, reject) => {
    release = resolve;
    fail = reject;
  });
  methods[name] = (...args: unknown[]) => {
    methods[name] = original;
    return ready.then(() => (answer ? answer.value : original(...args)));
  };
  return { release, fail };
}

/** The next call of `name` fails with `e`; it is recorded like any other. */
function failNextOf(name: Method, e: Error) {
  const methods = service as unknown as Record<Method, (...args: unknown[]) => Promise<unknown>>;
  const original = methods[name];
  methods[name] = (...args: unknown[]) => {
    methods[name] = original;
    service.calls.push({ name, args });
    return Promise.reject(e);
  };
}

/** The next list answers exactly these items. */
function listOnce(items: RememberedItem[]) {
  const original = service.list;
  service.list = async () => {
    service.list = original;
    service.calls.push({ name: "list", args: [] });
    return items;
  };
}

function pageShow(persisted: boolean) {
  const event = new Event("pageshow");
  Object.defineProperty(event, "persisted", { value: persisted });
  act(() => {
    window.dispatchEvent(event);
  });
}

const BATTERY = "Battery life: high importance";
const RAM = "Must have: at least 16 GB RAM";
const alerts = () => [...document.querySelectorAll('[role="alert"]')].map((a) => a.textContent);
const statusText = () => document.querySelector('[role="status"]')?.textContent;

const item = (fields: Partial<RememberedItem>): RememberedItem => ({
  id: "10000000-0000-4000-9000-000000000001",
  kind: "weight",
  category: "laptop",
  text: "Screen: some importance",
  weight: 4,
  active: null,
  createdAt: Date.parse("2026-11-01T08:00:00Z"),
  updatedAt: Date.parse("2026-11-02T08:00:00Z"),
  ...fields,
});

async function confirmForgetAll() {
  await act(async () => {
    await import("@/components/account/ForgetAllDialog"); // the lazy dialog, ready before it is opened
  });
  click(button("Forget everything"));
  await settle();
  const confirm = [
    ...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button'),
  ].find((b) => b.textContent?.trim() === "Forget everything")!;
  click(confirm);
  await settle();
}

describe("what we remember, the rarer moments", () => {
  it("a failure that isn't the memory's own says something went wrong", async () => {
    failNextOf("list", new Error("boom"));
    await showSection();
    expect(alerts()[0]).toContain(MEMORY_MESSAGES.unknown);
    expect(button("Try again")).toBeTruthy();
  });

  it("a list answered after the page has gone changes nothing and signs nobody out", async () => {
    const { auth, dropped } = fakeAuth();
    setAuthServiceForTests(auth);
    const list = holdNext("list");
    await showSection();
    expect(document.body.textContent).toContain("Loading what we remember…");
    act(() => root?.unmount());
    root = null;
    list.fail(new MemoryError("signedOut"));
    await settle();
    expect(dropped()).toBe(0);
  });

  it("a 404 whose fresh list then fails closes the open form and offers Try again", async () => {
    await showSection();
    failNextOf("forget", new MemoryError("notFound"));
    failNextOf("list", new MemoryError("unavailable"));
    click(button(`Forget "${BATTERY}"`));
    click(button('Change "Light enough to carry to college every day"'));
    expect(document.querySelector("form")).not.toBeNull();
    await tick(UNDO_MS);
    await settle();
    expect(document.querySelector("form")).toBeNull();
    expect(alerts()).toEqual([MEMORY_MESSAGES.notFound, `${MEMORY_MESSAGES.unavailable}Try again`]);
    expect(rows()).toHaveLength(0);
  });

  it("a page brought back from the browser's cache reads the list again; a fresh page doesn't", async () => {
    await showSection();
    pageShow(false);
    expect(calls("list")).toHaveLength(1);

    const forgetting = holdNext("forget");
    click(button(`Forget "${BATTERY}"`));
    await tick(UNDO_MS); // the forget is on its way
    const listing = holdNext("list");
    pageShow(true);
    expect(calls("list")).toHaveLength(1); // held, so still loading
    expect(document.body.textContent).toContain("Loading what we remember…");
    expect(() => button(/^Undo/)).toThrow();

    forgetting.release(); // answered while the list is loading
    await settle();
    expect(statusText()).toBe(`Forgotten: ${BATTERY}`);
    listing.release();
    await settle();
    expect(calls("list")).toHaveLength(2);
    expect(texts()).not.toContain(BATTERY);
    expect(texts().length).toBeGreaterThan(0);
  });

  it("a forget that fails after Forget everything has covered it says nothing more", async () => {
    await showSection();
    const forgetting = holdNext("forget");
    click(button(`Forget "${BATTERY}"`));
    await tick(UNDO_MS);
    await confirmForgetAll();
    expect(calls("forgetAll")).toHaveLength(1);
    expect(statusText()).toBe("Everything ShopSense remembered about you is forgotten.");
    expect(document.body.textContent).toContain(EMPTY_MEMORY);
    expect(document.activeElement?.id).toBe("memory-title");

    forgetting.fail(new MemoryError("unavailable"));
    await settle();
    expect(alerts()).toEqual([]);
    expect(statusText()).toBe("Everything ShopSense remembered about you is forgotten.");
    expect(rows()).toHaveLength(0);
  });

  it("Forget everything with one thing remembered says so, and Keep them keeps it", async () => {
    listOnce([item({})]);
    await showSection();
    await act(async () => {
      await import("@/components/account/ForgetAllDialog");
    });
    click(button("Forget everything"));
    await settle();
    const dialog = document.querySelector('[role="alertdialog"]')!;
    expect(dialog.textContent).toContain(
      "This deletes the 1 thing ShopSense remembers about you. Your saved searches and your account stay.",
    );
    const keep = [...dialog.querySelectorAll("button")].find(
      (b) => b.textContent?.trim() === "Keep them",
    )!;
    click(keep);
    await settle();
    expect(document.querySelector('[role="alertdialog"]')).toBeNull();
    expect(calls("forgetAll")).toEqual([]);
    expect(texts()).toEqual(["Screen: some importance"]);
  });

  it("Undo pressed just as the 5 seconds end keeps nothing: the forget has gone", async () => {
    await showSection();
    click(button(`Forget "${BATTERY}"`));
    await tick(UNDO_MS - 1);
    const undo = button(`Undo: keep "${BATTERY}"`);
    act(() => {
      vi.advanceTimersByTime(1); // the forget goes
      undo.click(); // the same moment, before the Undo is taken away
    });
    await settle();
    expect(calls("forget")).toHaveLength(1);
    expect(texts()).not.toContain(BATTERY);
    expect(statusText()).toBe(`Forgotten: ${BATTERY}`);
  });

  it("a change answered while the list is being read again is kept by the fresh list", async () => {
    await showSection();
    const editing = holdNext("edit");
    click(button(`Switch off "${RAM}"`));
    const listing = holdNext("list");
    pageShow(true);
    editing.release();
    await settle();
    expect(statusText()).toBe(`Saved: ${RAM}`);
    listing.release();
    await settle();
    expect(button(`Switch on "${RAM}"`)).toBeTruthy();
  });

  it("a must-have changed meanwhile (409) leaves another item's open form open", async () => {
    await showSection();
    click(button(`Change "${BATTERY}"`));
    failNextOf("edit", new MemoryError("changed"));
    click(button(`Switch off "${RAM}"`));
    await settle();
    expect(alerts()).toContain(MEMORY_MESSAGES.changed);
    expect(document.querySelector("form")?.getAttribute("aria-label")).toBe(`Change "${BATTERY}"`);
    expect(document.activeElement?.id).toBe("memory-title");
  });

  it("Download my data pressed twice makes one file, and the file's address is let go after a second", async () => {
    const created = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:memory");
    const revoked = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await showSection();
    const downloading = holdNext("download");
    click(button("Download my data"));
    expect(statusText()).toBe("Preparing your file…");
    expect(button("Download my data").getAttribute("aria-disabled")).toBe("true");
    click(button("Download my data"));
    downloading.release();
    await settle();
    expect(calls("download")).toHaveLength(1);
    expect(created).toHaveBeenCalledTimes(1);
    expect(statusText()).toBe(`Your file is downloading: ${EXPORT_FILE}`);
    expect(revoked).not.toHaveBeenCalled();
    await tick(1_000);
    expect(revoked).toHaveBeenCalledWith("blob:memory");
  });

  it("a download that fails says so and clears the status", async () => {
    await showSection();
    failNextOf("download", new MemoryError("unavailable"));
    click(button("Download my data"));
    await settle();
    expect(statusText()).toBe("");
    expect(alerts()).toEqual([`We couldn't make your file. ${MEMORY_MESSAGES.unavailable}`]);
  });

  it("a priority with no weight yet starts with an empty number box, which must be filled", async () => {
    listOnce([item({ weight: null })]);
    await showSection();
    click(button('Change "Screen: some importance"'));
    const weight = document.querySelector<HTMLInputElement>('form input[type="number"]')!;
    expect(weight.value).toBe("");
    submit(document.querySelector("form")!);
    expect(document.querySelector("form")?.textContent).toContain("Use a number from 0 to 10.");
    expect(weight.getAttribute("aria-invalid")).toBe("true");
    expect(calls("edit")).toEqual([]);
  });

  it("saving with nothing changed closes the form without a call", async () => {
    await showSection();
    click(button(`Change "${BATTERY}"`));
    submit(document.querySelector("form")!);
    await tick();
    expect(document.querySelector("form")).toBeNull();
    expect(calls("edit")).toEqual([]);
  });

  it("Save pressed again while saving sends nothing more", async () => {
    await showSection();
    click(button(`Change "${BATTERY}"`));
    const form = document.querySelector("form")!;
    type(form.querySelector<HTMLInputElement>('input[type="number"]')!, "5");
    const editing = holdNext("edit");
    submit(form);
    await tick();
    expect(form.querySelector('button[type="submit"]')?.textContent).toBe("Saving…");
    submit(form);
    editing.release();
    await settle();
    expect(calls("edit")).toHaveLength(1);
    expect(texts()).toContain("Battery life: medium importance");
  });

  it("a change that can't be saved says why inside the form, which stays open", async () => {
    await showSection();
    click(button(`Change "${BATTERY}"`));
    const form = document.querySelector("form")!;
    type(form.querySelector<HTMLInputElement>('input[type="number"]')!, "2");
    failNextOf("edit", new MemoryError("unavailable"));
    submit(form);
    await settle();
    expect(form.querySelector('[role="alert"]')?.textContent).toBe(MEMORY_MESSAGES.unavailable);
    expect(document.querySelector("form")).toBe(form);
  });
});

describe("what we remember, while busy", () => {
  it("a forget answered after Forget everything leaves its sentence in place", async () => {
    await showSection();
    const forgetting = holdNext("forget", { value: undefined });
    click(button(`Forget "${BATTERY}"`));
    await tick(UNDO_MS);
    await confirmForgetAll();
    forgetting.release();
    await settle();
    expect(statusText()).toBe("Everything ShopSense remembered about you is forgotten.");
    expect(alerts()).toEqual([]);
  });

  it("when the forget goes while its Undo has focus, focus moves to the heading", async () => {
    await showSection();
    click(button(`Forget "${BATTERY}"`));
    // Forget moves focus to its Undo once the frame is drawn.
    await act(async () => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())));
    expect(document.activeElement).toBe(button(`Undo: keep "${BATTERY}"`));
    await tick(UNDO_MS);
    expect(document.activeElement?.id).toBe("memory-title");
  });

  it("Download my data does nothing until the list has loaded", async () => {
    failNextOf("list", new MemoryError("unavailable"));
    await showSection();
    expect(button("Download my data").getAttribute("aria-disabled")).toBe("true");
    click(button("Download my data"));
    await settle();
    expect(calls("download")).toEqual([]);
    expect(statusText()).toBe("");
  });

  it("while a must-have is saving, its switch and Forget do nothing", async () => {
    await showSection();
    const editing = holdNext("edit");
    click(button(`Switch off "${RAM}"`));
    await tick();
    const saving = button(`Saving… "${RAM}"`);
    expect(saving.getAttribute("aria-disabled")).toBe("true");
    click(saving);
    click(button(`Forget "${RAM}"`));
    expect(calls("holdForget")).toEqual([]);
    expect(texts()).toContain(RAM);
    editing.release();
    await settle();
    expect(calls("edit")).toHaveLength(1);
    expect(button(`Switch on "${RAM}"`)).toBeTruthy();
  });

  it("keys other than Escape leave the change form open", async () => {
    await showSection();
    click(button(`Change "${BATTERY}"`));
    const weight = document.querySelector<HTMLInputElement>('form input[type="number"]')!;
    act(() => {
      weight.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    });
    expect(document.querySelector("form")).not.toBeNull();
    expect(calls("edit")).toEqual([]);
  });
});

describe("the delete dialog, more ways", () => {
  async function openDialog(onClose: () => void = () => {}) {
    const auth = fakeAuth();
    setAuthServiceForTests(auth.auth);
    await render(<DeleteAccountDialog onClose={onClose} />);
    const box = document.querySelector<HTMLInputElement>("#confirm-delete")!;
    return { auth, box, form: box.closest("form")! };
  }

  function escape() {
    act(() => {
      document.activeElement!.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Escape", bubbles: true }),
      );
    });
  }

  it("starts in the box; Keep my account and Escape close it", async () => {
    const onClose = vi.fn();
    const { box } = await openDialog(onClose);
    expect(document.activeElement).toBe(box);
    escape();
    expect(onClose).toHaveBeenCalledTimes(1);
    const keep = [...document.querySelectorAll("button")].find(
      (b) => b.textContent?.trim() === "Keep my account",
    )!;
    click(keep);
    expect(onClose).toHaveBeenCalledTimes(2);
    expect(calls("deleteAccount")).toEqual([]);
  });

  it("gives focus back to the button that opened it", async () => {
    const auth = fakeAuth();
    setAuthServiceForTests(auth.auth);
    function Account() {
      const [open, setOpen] = useState(false);
      return (
        <main>
          <h1 tabIndex={-1}>Your profile</h1>
          <button type="button" onClick={() => setOpen(true)}>
            Delete account
          </button>
          {open && <DeleteAccountDialog onClose={() => setOpen(false)} />}
        </main>
      );
    }
    await render(<Account />);
    const opener = button("Delete account");
    opener.focus();
    click(opener);
    await tick();
    click(button("Keep my account"));
    await tick();
    expect(document.querySelector('[role="alertdialog"]')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("while deleting, says so, can't be closed, and a second press sends nothing more", async () => {
    const onClose = vi.fn();
    const { auth, box, form } = await openDialog(onClose);
    type(box, "Delete ");
    const deleting = holdNext("deleteAccount");
    submit(form);
    await tick();
    const dialog = document.querySelector('[role="alertdialog"]')!;
    expect(dialog.getAttribute("aria-busy")).toBe("true");
    expect(dialog.querySelector('[role="status"]')?.textContent).toBe("Deleting your account…");
    expect(dialog.querySelector('button[type="submit"]')?.textContent).toBe("Deleting…");
    expect(box.readOnly).toBe(true);
    submit(form);
    escape();
    expect(onClose).not.toHaveBeenCalled();
    expect(document.querySelector('[role="alertdialog"]')).not.toBeNull();
    deleting.release();
    await settle();
    expect(calls("deleteAccount")).toHaveLength(1);
    expect(auth.signedOut).toEqual([DELETED_PATH]);
  });

  it("a sign-in no longer accepted closes it and signs the shopper out here", async () => {
    const onClose = vi.fn();
    const { auth, box, form } = await openDialog(onClose);
    type(box, "delete");
    failNextOf("deleteAccount", new MemoryError("signedOut"));
    submit(form);
    await settle();
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(auth.dropped()).toBe(1);
    expect(auth.signedOut).toEqual([]);
    expect(document.querySelector("#confirm-delete-problem")).toBeNull();
  });

  it("any other failure says something went wrong, and stays open", async () => {
    const { auth, box, form } = await openDialog();
    type(box, "delete");
    failNextOf("deleteAccount", new Error("boom"));
    submit(form);
    await settle();
    expect(document.querySelector("#confirm-delete-problem")?.textContent).toBe(
      MEMORY_MESSAGES.unknown,
    );
    expect(box.getAttribute("aria-invalid")).toBeNull();
    expect(auth.signedOut).toEqual([]);
  });

  it("still signs out to the confirmation page when the tab can't store the note", async () => {
    const { auth, box, form } = await openDialog();
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("storage is off");
    });
    type(box, "delete");
    submit(form);
    await settle();
    expect(auth.signedOut).toEqual([DELETED_PATH]);
  });
});
