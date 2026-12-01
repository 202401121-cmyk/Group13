/** A search's session in this tab: read only for a real session ID, and after hydration. */
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Brief } from "@/lib/request/types";
import { createSession, loadSession, useSession, type Session } from "./store";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ID = "sess_0123456789abcdef01234567";
const brief = { category: "laptop" } as unknown as Brief;

beforeEach(() => sessionStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("loadSession", () => {
  it("never reads storage for an ID in another shape", () => {
    sessionStorage.setItem("shopsense.session.not-a-session", JSON.stringify({ id: "x", brief }));
    const read = vi.spyOn(Storage.prototype, "getItem");
    expect(loadSession("not-a-session")).toBeNull();
    expect(read).not.toHaveBeenCalled();
  });

  it("is null for a session this tab doesn't have", () => {
    expect(loadSession(ID)).toBeNull();
  });

  it("is null when storage can't be read, or holds something that isn't JSON", () => {
    sessionStorage.setItem(`shopsense.session.${ID}`, "{not json");
    expect(loadSession(ID)).toBeNull();
    createSession(brief, ID);
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage blocked");
    });
    expect(loadSession(ID)).toBeNull();
  });
});

describe("useSession", () => {
  let root: Root | null = null;
  let host: HTMLDivElement;
  const seen: (Session | null | undefined)[] = [];

  function Probe({ id }: { id: string }) {
    seen.push(useSession(id));
    return null;
  }

  beforeEach(() => {
    seen.length = 0;
    host = document.createElement("div");
    root = createRoot(host);
  });
  afterEach(() => {
    act(() => root?.unmount());
    root = null;
  });

  it("is undefined on the first paint, then the stored session", () => {
    createSession(brief, ID);
    act(() => root!.render(<Probe id={ID} />));
    expect(seen[0]).toBeUndefined();
    expect(seen.at(-1)).toEqual({ id: ID, brief });
  });

  it("is null for a session that isn't there, and reads again when the ID changes", () => {
    act(() => root!.render(<Probe id={ID} />));
    expect(seen.at(-1)).toBeNull();
    const other = "sess_abcdefabcdefabcdefabcdef";
    createSession(brief, other);
    act(() => root!.render(<Probe id={other} />));
    expect(seen.at(-1)).toEqual({ id: other, brief });
  });
});
