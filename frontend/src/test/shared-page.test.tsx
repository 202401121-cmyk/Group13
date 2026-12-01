/**
 * US-37: the shared page, /shared/<token>, as its route renders it for anyone, with no sign-in: the results read-only
 * with when the search finished and when the link stops working; one answer for a link that is unknown, turned off or
 * expired; and a retry for a failure that may pass. Nothing on it asks who is looking.
 */
import type { ComponentType, ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  button,
  byRole,
  fakeRouter,
  heading,
  link,
  mount,
  pageText,
  press,
  unmount,
} from "@/test/helpers/routeHarness";
import { setShareServiceForTests } from "@/lib/share/service";
import { SHARE_MESSAGES, ShareError, type SharedView } from "@/lib/share/types";
import type { ResearchResult } from "@/lib/results/types";
import { Route } from "@/routes/shared.$token";

const shown = vi.hoisted(() => ({ props: null as Record<string, unknown> | null }));

vi.mock(
  "@tanstack/react-router",
  async () => (await import("./helpers/routeHarness")).routerModule,
);
vi.mock("@/components/shopsense/PageShell", () => ({
  PageShell: ({ children }: { children: ReactNode }) => <main>{children}</main>,
}));
vi.mock("@/components/results/ResultsView", () => ({
  ResultsView: (props: { heading: string; before?: ReactNode } & Record<string, unknown>) => {
    shown.props = props;
    return (
      <section>
        <h1>{props.heading}</h1>
        {props.before}
      </section>
    );
  },
}));

const Page = Route.options.component as ComponentType;
const TOKEN = "Ab3_-9xxxxxxxxxxxxxxxx";
const FINISHED = Date.UTC(2026, 11, 1, 9, 0);
const UNTIL = Date.UTC(2026, 11, 31, 9, 0);
const result = { products: [], saved: true } as unknown as ResearchResult;
const day = (ms: number) => new Intl.DateTimeFormat("en-IN", { dateStyle: "long" }).format(ms);

function sharing(open: (token: string) => Promise<SharedView>) {
  const spy = vi.fn(open);
  setShareServiceForTests({ isMock: true, create: vi.fn(), revoke: vi.fn(), open: spy });
  return spy;
}

async function show(token = TOKEN) {
  fakeRouter.params = { token };
  await mount(<Page />);
}

afterEach(() => {
  unmount();
  fakeRouter.clear();
  shown.props = null;
  setShareServiceForTests(null);
});

describe("the shared page", () => {
  it("asks search engines not to list it, and sends no address on", () => {
    const head = (Route.options.head as () => { meta: Record<string, string>[] })();
    expect(head.meta).toContainEqual({ title: "Shared results — ShopSense" });
    expect(head.meta).toContainEqual({ name: "robots", content: "noindex, nofollow" });
    expect(head.meta).toContainEqual({ name: "referrer", content: "no-referrer" });
  });

  it("says it is opening the results until they come", async () => {
    sharing(() => new Promise<SharedView>(() => undefined));
    await show();
    expect(byRole("status")).toEqual(["Opening the shared results…"]);
  });

  it("shows the results read-only, with when the search finished and the link stops", async () => {
    const open = sharing(async () => ({
      category: "air_fryer",
      finishedAt: FINISHED,
      expiresAt: UNTIL,
      result,
    }));
    await show();
    expect(open).toHaveBeenCalledWith(TOKEN);
    expect(heading()).toHaveTextContent("Shared air fryer results");
    expect(pageText()).toContain("Someone shared these results with you. They are read-only.");
    expect(pageText()).toContain(
      `The search finished ${day(FINISHED)}, and this link works until ${day(UNTIL)}.`,
    );
    expect(shown.props?.["result"]).toBe(result);
    expect(shown.props?.["sessionId"]).toBeNull(); // nothing to change: no session
    expect(shown.props?.["fileName"]).toBe("air_fryer");
    expect(button(/Make a share link/)).toBeUndefined(); // only an owner shares, from My searches
  });

  it("with no kind of product, says shared results", async () => {
    sharing(async () => ({ category: null, finishedAt: FINISHED, expiresAt: UNTIL, result }));
    await show();
    expect(heading()).toHaveTextContent("Shared results");
  });

  it("says a link that is gone doesn't work, the same for every reason, and offers a search", async () => {
    sharing(async () => {
      throw new ShareError("linkGone");
    });
    await show("nope");
    expect(heading()).toHaveTextContent("This link doesn't work");
    expect(pageText()).toContain(SHARE_MESSAGES.linkGone);
    expect(link("Start a search")?.getAttribute("href")).toBe("/");
  });

  it("says why it couldn't open the results, and tries again when asked", async () => {
    let fail = true;
    const open = sharing(async () => {
      if (fail) throw new ShareError("unavailable");
      return { category: "laptop", finishedAt: FINISHED, expiresAt: UNTIL, result };
    });
    await show();
    expect(heading()).toHaveTextContent("Shared results");
    expect(byRole("alert")[0]).toContain(SHARE_MESSAGES.unavailable);
    fail = false;
    await press(button("Try again"));
    expect(open).toHaveBeenCalledTimes(2);
    expect(heading()).toHaveTextContent("Shared laptop results");
  });

  it("an unexpected failure gets the general message", async () => {
    sharing(async () => {
      throw new TypeError("boom");
    });
    await show();
    expect(byRole("alert")[0]).toContain(SHARE_MESSAGES.unknown);
  });
});
