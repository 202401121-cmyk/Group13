/**
 * The home page's request box (it hands the request to the request page in history state, never in the address),
 * the sign-in prompt on a shopper's own pages, and the "Stop research?" dialog. Rendered with React itself; the
 * router is a stand-in.
 */
import { act, useState, type ReactElement, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { ResearchInput } from "@/components/shopsense/ResearchInput";
import { SignInPrompt } from "@/components/account/SignInPrompt";
import StopResearchDialog from "@/components/results/StopResearchDialog";

const navigate = vi.hoisted(() => vi.fn(async () => undefined));

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigate,
  Link: ({
    to,
    search,
    children,
    className,
  }: {
    to: string;
    search?: Record<string, string>;
    children: ReactNode;
    className?: string;
  }) => (
    <a href={search ? `${to}?${new URLSearchParams(search).toString()}` : to} className={className}>
      {children}
    </a>
  ),
}));

let root: Root | null = null;
let host: HTMLElement;

beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
  navigate.mockClear();
});

async function render(element: ReactElement) {
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  await act(async () => root!.render(element));
  return host;
}

function type(el: HTMLTextAreaElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
  act(() => {
    setter.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function buttonNamed(name: string): HTMLButtonElement | undefined {
  return [...document.querySelectorAll("button")].find(
    (b) => (b.textContent ?? "").trim() === name,
  );
}

describe("the home page's request box", () => {
  function box() {
    const label = host.querySelector('label[for="research-query"]')!;
    expect(label.textContent).toBe("Describe what you're looking for");
    return host.querySelector<HTMLTextAreaElement>("#research-query")!;
  }

  it("refuses an empty or blank request with a sentence, and goes nowhere", async () => {
    await render(<ResearchInput />);
    expect(box().getAttribute("aria-invalid")).toBe("false");
    act(() => buttonNamed("Start my research")!.click());
    const alert = host.querySelector('[role="alert"]');
    expect(alert?.textContent).toBe("Tell us a little about what you're looking for first.");
    expect(box().getAttribute("aria-invalid")).toBe("true");

    type(box(), "   \n ");
    act(() => buttonNamed("Start my research")!.click());
    expect(host.querySelector('[role="alert"]')).not.toBeNull();
    expect(navigate).not.toHaveBeenCalled();
  });

  it("starts research with the trimmed request in history state, never in the address", async () => {
    await render(<ResearchInput />);
    act(() => buttonNamed("Start my research")!.click()); // an error first, cleared by a good request
    type(box(), "  A quiet laptop for coding under ₹70,000  ");
    act(() => buttonNamed("Start my research")!.click());

    expect(host.querySelector('[role="alert"]')).toBeNull();
    expect(box().getAttribute("aria-invalid")).toBe("false");
    expect(navigate).toHaveBeenCalledTimes(1);
    const [{ to, state }] = navigate.mock.calls[0] as unknown as [
      { to: string; state: (prev: Record<string, unknown>) => Record<string, unknown> },
    ];
    expect(to).toBe("/research");
    expect(state({ key: "k1" })).toEqual({
      key: "k1",
      request: "A quiet laptop for coding under ₹70,000",
    });
  });
});

describe("the sign-in prompt on a shopper's own pages", () => {
  it("says it is checking while the session is read", async () => {
    await render(<SignInPrompt state={{ status: "loading" }} returnTo="/my-searches" />);
    const status = host.querySelector('[role="status"]')!;
    expect(status.getAttribute("aria-label")).toBe("Checking whether you're signed in");
    expect(status.textContent).toBe("Checking whether you're signed in…");
    expect(host.querySelector("a")).toBeNull();
  });

  it("says there is nothing to show where sign-in isn't set up", async () => {
    await render(<SignInPrompt state={{ status: "unavailable" }} returnTo="/my-searches" />);
    expect(host.textContent).toBe(
      "Sign-in isn't available on this site, so there are no saved searches to show. You can still search as a guest.",
    );
    expect(host.querySelector("a")).toBeNull();
  });

  it("asks a guest to sign in, coming back to this page", async () => {
    await render(<SignInPrompt state={{ status: "guest" }} returnTo="/my-searches?page=2#top" />);
    expect(host.textContent).toContain("Sign in to see your saved searches");
    expect(host.textContent).toContain(
      "Searches you finish while signed in are kept here. Ones you make as a guest aren't.",
    );
    const signIn = host.querySelector("a")!;
    expect(signIn.textContent).toBe("Sign in ");
    expect(signIn.getAttribute("href")).toBe("/sign-in?next=%2Fmy-searches%3Fpage%3D2");
  });

  it("never sends the shopper off the site afterwards", async () => {
    await render(<SignInPrompt state={{ status: "guest" }} returnTo="//evil.example" />);
    expect(host.querySelector("a")!.getAttribute("href")).toBe("/sign-in?next=%2F");
  });
});

describe("the Stop research dialog", () => {
  function dialog() {
    return document.querySelector('[role="alertdialog"]');
  }

  it("for the page's own button: says the search ends, and starts on Keep researching", async () => {
    await render(<StopResearchDialog leaving={false} onKeep={vi.fn()} onStop={vi.fn()} />);
    expect(dialog()?.querySelector("h2")?.textContent).toBe("Stop research?");
    expect(dialog()?.textContent).toContain(
      "This ends the search. Your brief and answers are kept.",
    );
    expect(document.activeElement).toBe(document.getElementById("keep-researching"));
    expect(document.activeElement?.textContent).toBe("Keep researching");
  });

  it("when leaving the page: says leaving stops the research", async () => {
    await render(<StopResearchDialog leaving onKeep={vi.fn()} onStop={vi.fn()} />);
    expect(dialog()?.textContent).toContain(
      "Leaving this page stops the research. Your brief and answers are kept.",
    );
  });

  it("Stop research stops it", async () => {
    const onKeep = vi.fn();
    const onStop = vi.fn();
    await render(<StopResearchDialog leaving={false} onKeep={onKeep} onStop={onStop} />);
    act(() => buttonNamed("Stop research")!.click());
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  /** The results page: the dialog shows until the shopper keeps researching. */
  function Results({ onKeep, onStop }: { onKeep: () => void; onStop: () => void }) {
    const [open, setOpen] = useState(true);
    return (
      <main>
        <h1 tabIndex={-1}>Your results</h1>
        {open && (
          <StopResearchDialog
            leaving
            onKeep={() => {
              onKeep();
              setOpen(false);
            }}
            onStop={onStop}
          />
        )}
      </main>
    );
  }

  async function keep() {
    act(() => buttonNamed("Keep researching")!.click());
    await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
  }

  it("Keep researching keeps it going and gives focus back to the control that opened it", async () => {
    const opener = document.body.appendChild(document.createElement("button"));
    opener.textContent = "Back to brief";
    opener.focus();
    const onKeep = vi.fn();
    const onStop = vi.fn();
    await render(<Results onKeep={onKeep} onStop={onStop} />);
    expect(document.activeElement?.id).toBe("keep-researching");
    await keep(); // the dialog library gives focus back after a tick
    expect(onKeep).toHaveBeenCalledTimes(1);
    expect(onStop).not.toHaveBeenCalled();
    expect(dialog()).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("gives focus to the page's heading when the control that opened it is gone", async () => {
    const opener = document.body.appendChild(document.createElement("button"));
    opener.focus();
    await render(<Results onKeep={vi.fn()} onStop={vi.fn()} />);
    opener.remove();
    await keep(); // the dialog library gives focus back after a tick
    expect(document.activeElement?.textContent).toBe("Your results");
  });

  it("Escape keeps the research going too", async () => {
    const onKeep = vi.fn();
    await render(<StopResearchDialog leaving={false} onKeep={onKeep} onStop={vi.fn()} />);
    act(() => {
      document.activeElement!.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Escape", bubbles: true }),
      );
    });
    expect(onKeep).toHaveBeenCalledTimes(1);
  });
});
