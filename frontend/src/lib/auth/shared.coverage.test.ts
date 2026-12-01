/**
 * The shared state holder's remaining cases (D-80): a listener that unsubscribed hears nothing, "loading" says nothing
 * about who is searching, storage that can't be read never reloads the page, and with no reload given a change is
 * still marked. Also the name Google gave, when there is no metadata at all.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GUEST, WHO_KEY } from "./sessionReset";
import { nameFrom, RESET_KEY, stateHolder } from "./shared";
import type { AuthState } from "./types";

const signedIn = (id: string): AuthState => ({ status: "signedIn", user: { id, name: null } });

beforeEach(() => sessionStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("stateHolder", () => {
  it("stops telling a listener that unsubscribed", () => {
    const holder = stateHolder({ status: "loading" });
    const heard: AuthState[] = [];
    const stop = holder.subscribe((s) => heard.push(s));
    holder.set({ status: "guest" });
    stop();
    holder.set(signedIn("u1"));
    expect(heard).toEqual([{ status: "guest" }]);
    expect(holder.get()).toEqual(signedIn("u1"));
  });

  it("'loading' and 'unavailable' say nothing about who is searching: the first real state is still the page's first look", () => {
    sessionStorage.setItem(WHO_KEY, "u1");
    sessionStorage.setItem(RESET_KEY, "1"); // this page was loaded by a sign-out
    const whoChanged = vi.fn();
    const holder = stateHolder({ status: "loading" }, whoChanged);
    holder.set({ status: "loading" });
    holder.set({ status: "unavailable" });
    expect(sessionStorage.getItem(WHO_KEY)).toBe("u1"); // nothing noted yet
    holder.set({ status: "guest" });
    expect(sessionStorage.getItem(WHO_KEY)).toBe(GUEST);
    expect(sessionStorage.getItem(RESET_KEY)).toBeNull(); // the reset was taken: no second load
    expect(whoChanged).not.toHaveBeenCalled();
  });

  it("storage that can't be read never reloads the page", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage blocked");
    });
    const whoChanged = vi.fn();
    const heard: AuthState[] = [];
    const holder = stateHolder({ status: "loading" }, whoChanged);
    holder.subscribe((s) => heard.push(s));
    holder.set(signedIn("u2"));
    holder.set({ status: "guest" });
    expect(heard).toEqual([signedIn("u2"), { status: "guest" }]);
    expect(whoChanged).not.toHaveBeenCalled();
  });

  it("with no reload given, a change of who is searching is still marked for the next page", () => {
    sessionStorage.setItem(WHO_KEY, GUEST);
    const holder = stateHolder({ status: "loading" });
    holder.set(signedIn("u3"));
    expect(sessionStorage.getItem(WHO_KEY)).toBe("u3");
    expect(sessionStorage.getItem(RESET_KEY)).toBe("1");
  });
});

describe("nameFrom", () => {
  it("has no name without metadata", () => {
    expect(nameFrom(undefined)).toBeNull();
    expect(nameFrom(null)).toBeNull();
    expect(nameFrom("Asha")).toBeNull();
  });
});
