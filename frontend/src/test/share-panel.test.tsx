/**
 * US-37: the share panel on a saved search. The owner makes a link (shown once, with when it stops working), copies
 * it, and turns it off; "Turn off sharing" turns off a link made earlier. Each failure says what happened, and a
 * sign-in the backend no longer accepts hands the page back to sign-in.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { SharePanel } from "@/components/account/SharePanel";
import { setShareServiceForTests } from "@/lib/share/service";
import { SHARE_MESSAGES, ShareError, type ShareService } from "@/lib/share/types";
import {
  button,
  byRole,
  heading,
  mount,
  pageText,
  press,
  unmount,
} from "@/test/helpers/routeHarness";

const ID = "3f2a9c1e-8b7d-4e6f-a5c4-1d2e3f4a5b6c";
const URL_ = "https://shopsense.example/shared/Ab3_-9xxxxxxxxxxxxxxxx";
const UNTIL = Date.UTC(2026, 11, 31, 9, 0);

function service(over: Partial<ShareService> = {}) {
  const fake = {
    isMock: true,
    create: vi.fn(async () => ({ url: URL_, expiresAt: UNTIL })),
    revoke: vi.fn(async () => undefined),
    open: vi.fn(),
    ...over,
  } as ShareService & { create: ReturnType<typeof vi.fn>; revoke: ReturnType<typeof vi.fn> };
  setShareServiceForTests(fake);
  return fake;
}

const address = () => document.querySelector<HTMLInputElement>("#share-address");

afterEach(() => {
  unmount();
  setShareServiceForTests(null);
});

describe("the share panel", () => {
  it("says what a link shares, and what it never does", async () => {
    service();
    await mount(<SharePanel searchId={ID} onSignedOut={vi.fn()} />);
    expect(heading(2)).toHaveTextContent("Share these results");
    expect(pageText()).toContain(
      "They won't see what you typed or your answers, but they will see how much each thing counted in the score.",
    );
    expect(pageText()).toContain("A link works for 30 days.");
    expect(document.querySelector("section")?.getAttribute("data-print")).toBe("hide");
  });

  it("makes a link, shows it once with its end date, and copies it", async () => {
    const fake = service();
    const copy = vi.fn(async () => undefined);
    await mount(<SharePanel searchId={ID} onSignedOut={vi.fn()} copy={copy} />);
    await press(button("Make a share link"));
    expect(fake.create).toHaveBeenCalledWith(ID);
    expect(address()?.value).toBe(URL_);
    expect(address()?.readOnly).toBe(true);
    const day = new Intl.DateTimeFormat("en-IN", { dateStyle: "long" }).format(UNTIL);
    expect(pageText()).toContain(`Your share link (works until ${day})`);
    expect(pageText()).toContain("we can't show it again");
    await press(button("Copy link"));
    expect(copy).toHaveBeenCalledWith(URL_);
    expect(byRole("status")).toEqual(["Link copied."]);
  });

  it("selects the link for the shopper when it can't be copied", async () => {
    service();
    await mount(
      <SharePanel
        searchId={ID}
        onSignedOut={vi.fn()}
        copy={() => Promise.reject(new Error("no clipboard"))}
      />,
    );
    await press(button("Make a share link"));
    const select = vi.spyOn(address()!, "select");
    await press(button("Copy link"));
    expect(select).toHaveBeenCalled();
    expect(byRole("status")).toEqual([
      "We couldn't copy the link. Select it and copy it yourself.",
    ]);
  });

  it("selects the whole link when it gets focus", async () => {
    service();
    await mount(<SharePanel searchId={ID} onSignedOut={vi.fn()} />);
    await press(button("Make a share link"));
    const select = vi.spyOn(address()!, "select");
    address()!.dispatchEvent(new FocusEvent("focus"));
    address()!.focus();
    expect(select).toHaveBeenCalled();
  });

  it("copies with the browser's clipboard by default", async () => {
    service();
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    await mount(<SharePanel searchId={ID} onSignedOut={vi.fn()} />);
    await press(button("Make a share link"));
    await press(button("Copy link"));
    expect(writeText).toHaveBeenCalledWith(URL_);
  });

  it("turns this link off, and then any earlier one", async () => {
    const fake = service();
    await mount(<SharePanel searchId={ID} onSignedOut={vi.fn()} />);
    await press(button("Make a share link"));
    await press(button("Turn off this link"));
    expect(fake.revoke).toHaveBeenCalledWith(ID);
    expect(address()).toBeNull();
    expect(byRole("status")).toEqual([
      "Sharing is off. Any link you made for this search no longer works.",
    ]);
    await press(button("Turn off sharing"));
    expect(fake.revoke).toHaveBeenCalledTimes(2);
  });

  it("says it is working, and holds both buttons meanwhile", async () => {
    service({ create: () => new Promise(() => undefined) });
    await mount(<SharePanel searchId={ID} onSignedOut={vi.fn()} />);
    await press(button("Make a share link"));
    expect(byRole("status")).toEqual(["Working on it…"]);
    expect(button("Make a share link")?.disabled).toBe(true);
    expect(button("Turn off sharing")?.disabled).toBe(true);
  });

  it.each([
    [new ShareError("notFound"), SHARE_MESSAGES.notFound],
    [new ShareError("unavailable"), SHARE_MESSAGES.unavailable],
    [new TypeError("boom"), SHARE_MESSAGES.unknown],
  ])("says what went wrong (%s)", async (error, message) => {
    service({ create: () => Promise.reject(error) });
    await mount(<SharePanel searchId={ID} onSignedOut={vi.fn()} />);
    await press(button("Make a share link"));
    expect(byRole("alert")[0]).toContain(message);
    expect(button("Make a share link")).toBeDefined(); // and can try again
  });

  it("hands a sign-in the backend no longer accepts back to the page", async () => {
    service({ revoke: () => Promise.reject(new ShareError("signedOut")) });
    const signedOut = vi.fn();
    await mount(<SharePanel searchId={ID} onSignedOut={signedOut} />);
    await press(button("Turn off sharing"));
    expect(signedOut).toHaveBeenCalledTimes(1);
    expect(document.querySelector('[role="alert"]')).toBeNull();
  });
});
