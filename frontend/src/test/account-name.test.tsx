/**
 * The signed-in shopper's name (US-30, S4-10): the profile's display name, asked for once per user however many
 * controls show it, else the name Google gave, else "Your account". A failed ask never ends the session unless the
 * backend refused it, and is asked again next time. The account and auth services are faked; the profile cache is
 * per user, so each test signs in a user of its own.
 */
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { useAccountName } from "@/hooks/useAccountName";
import { setAccountServiceForTests } from "@/lib/account/service";
import { AccountError, type AccountService } from "@/lib/account/types";
import { setAuthServiceForTests } from "@/lib/auth/service";
import type { AuthService, AuthState } from "@/lib/auth/types";

let root: Root | null = null;

beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
  setAuthServiceForTests(null);
  setAccountServiceForTests(null);
});

function Names({ states }: { states: AuthState[] }) {
  return (
    <>
      {states.map((s, i) => (
        <Name key={i} state={s} />
      ))}
    </>
  );
}

function Name({ state }: { state: AuthState }) {
  return <p>{useAccountName(state)}</p>;
}

async function settle() {
  await act(async () => new Promise((r) => setTimeout(r, 0)));
}

async function show(states: AuthState[]) {
  if (!root) root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root!.render(<Names states={states} />));
  await settle();
}

const shown = () => [...document.querySelectorAll("p")].map((p) => p.textContent);

const signedIn = (id: string, name: string | null = "Asha Rao"): AuthState => ({
  status: "signedIn",
  user: { id, name },
});

function fakeAccount(me: AccountService["me"]) {
  const spy = vi.fn(me);
  setAccountServiceForTests({
    isMock: true,
    me: spy,
    searches: async () => ({ items: [], nextCursor: null }),
    search: async () => {
      throw new AccountError("notFound");
    },
  });
  return spy;
}

function fakeAuth() {
  const dropSession = vi.fn(async () => undefined);
  setAuthServiceForTests({
    isMock: true,
    current: () => ({ status: "guest" }),
    subscribe: () => () => undefined,
    start: () => undefined,
    signIn: async () => undefined,
    signOut: async () => undefined,
    accessToken: async () => null,
    refreshedToken: async () => null,
    dropSession,
  } satisfies AuthService);
  return dropSession;
}

describe("useAccountName", () => {
  it("shows nothing for a guest", async () => {
    const me = fakeAccount(async () => ({ signedIn: true, displayName: "Never shown" }));
    await show([{ status: "guest" }]);
    expect(shown()).toEqual([""]);
    expect(me).not.toHaveBeenCalled();
  });

  it("asks for the profile once, however many controls show the name", async () => {
    const me = fakeAccount(async () => ({ signedIn: true, displayName: "Asha R." }));
    await show([signedIn("n1"), signedIn("n1")]);
    expect(shown()).toEqual(["Asha R.", "Asha R."]);
    await show([signedIn("n1"), signedIn("n1"), signedIn("n1")]); // a third control, later
    expect(shown()).toEqual(["Asha R.", "Asha R.", "Asha R."]);
    expect(me).toHaveBeenCalledTimes(1);
  });

  it("a profile that can't be read keeps the session and the name Google gave, and is asked again", async () => {
    const dropSession = fakeAuth();
    const me = fakeAccount(async () => {
      throw new AccountError("network");
    });
    await show([signedIn("n2")]);
    expect(shown()).toEqual(["Asha Rao"]);
    expect(dropSession).not.toHaveBeenCalled();
    await show([]);
    await show([signedIn("n2", null)]);
    expect(shown()).toEqual(["Your account"]);
    expect(me).toHaveBeenCalledTimes(2); // the failure wasn't kept
  });

  it("a session the backend refuses ends here, so the shopper goes on as a guest", async () => {
    const dropSession = fakeAuth();
    fakeAccount(async () => {
      throw new AccountError("signedOut");
    });
    await show([signedIn("n5")]);
    expect(dropSession).toHaveBeenCalledTimes(1);
    expect(shown()).toEqual(["Asha Rao"]); // until the auth service says guest
  });

  it("a slow failure for one shopper never throws away the next shopper's name", async () => {
    let fail: (e: unknown) => void = () => {};
    const me = fakeAccount(async () => ({ signedIn: true, displayName: "Ravi K." }));
    me.mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          fail = reject;
        }),
    );
    await show([signedIn("n3")]);
    await show([signedIn("n4")]); // another shopper signs in while the first ask waits
    expect(shown()).toEqual(["Ravi K."]);
    await act(async () => fail(new Error("offline")));
    await settle();
    await show([signedIn("n4"), signedIn("n4")]);
    expect(shown()).toEqual(["Ravi K.", "Ravi K."]);
    expect(me).toHaveBeenCalledTimes(2); // the second shopper's answer was kept
  });
});
