/**
 * The interview's own panels (US-03, US-39): the question card while a reply is thought about or has failed, the
 * answers so far (open and shut on a phone, a reply waiting, Forget), the answer box and the finished card, with the
 * shared not-found and loading screens. Rendered with React itself; made-up requests only.
 */
import { act, type ReactElement, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { AnswersSoFar, Completion, Composer, FocusCard } from "@/components/interview/Interview";
import { MissingSession, PageLoading } from "@/components/interview/shared";
import { initialInterview, type InterviewState } from "@/lib/interview/reducer";
import { ANSWER_COUNTER_FROM, MAX_ANSWER_LENGTH, type Step } from "@/lib/interview/types";

vi.mock("@tanstack/react-router", () => ({
  Link: ({
    to,
    params,
    children,
    className,
  }: {
    to: string;
    params?: Record<string, string>;
    children: ReactNode;
    className?: string;
  }) => (
    <a
      href={Object.entries(params ?? {}).reduce((path, [k, v]) => path.replace(`$${k}`, v), to)}
      className={className}
    >
      {children}
    </a>
  ),
}));

const SID = "sess_0123456789abcdef01234567";

let root: Root | null = null;

beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
  vi.useRealTimers();
});

function render(element: ReactElement): HTMLElement {
  act(() => root?.unmount());
  document.body.innerHTML = "";
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  act(() => root!.render(element));
  return host;
}

function rerender(element: ReactElement) {
  act(() => root!.render(element));
}

function button(name: string): HTMLButtonElement {
  const found = findButton(name);
  if (!found) throw new Error(`no button ${name}`);
  return found;
}

function findButton(name: string): HTMLButtonElement | undefined {
  return [...document.querySelectorAll("button")].find(
    (b) => b.getAttribute("aria-label") === name || b.textContent?.trim() === name,
  );
}

function key(field: HTMLElement, init: KeyboardEventInit & { keyCode?: number }) {
  const event = new KeyboardEvent("keydown", { bubbles: true, cancelable: true, ...init });
  act(() => {
    field.dispatchEvent(event);
  });
  return event;
}

const step: Step = {
  kind: "question",
  criterionId: "cpu",
  questionId: "q_cpu",
  question: "CPU performance: how much does it matter to you?",
  note: null,
  why: null,
  replies: ["Low", "Medium", "High"],
  terms: [],
};

describe("the question card", () => {
  const replies = () => [
    ...document.querySelectorAll<HTMLButtonElement>(
      '[aria-label="Quick replies for question 1"] button',
    ),
  ];

  function card(props: { busy?: boolean; thinking?: boolean; error?: string | null } = {}) {
    const calls = { onReply: vi.fn(), onSkip: vi.fn(), onRetry: vi.fn() };
    render(
      <FocusCard
        step={step}
        number={1}
        selected={null}
        busy={props.busy ?? false}
        thinking={props.thinking ?? false}
        error={props.error ?? null}
        {...calls}
      />,
    );
    return calls;
  }

  it("while a typed reply is thought about, says so and holds every button", () => {
    card({ busy: true, thinking: true });
    expect(document.body.textContent).toContain("Thinking about your answer");
    expect(replies().map((b) => b.disabled)).toEqual([true, true, true]);
    expect(button("Skip this question").disabled).toBe(true);
  });

  it("busy with a quick reply holds the buttons without the thinking line", () => {
    card({ busy: true, thinking: false });
    expect(replies().map((b) => b.disabled)).toEqual([true, true, true]);
    expect(document.body.textContent).not.toContain("Thinking about your answer");
  });

  it("a failed reply says why, and Try again retries it", () => {
    const { onRetry } = card({ error: "That took too long. Please try again." });
    const alert = document.querySelector('[role="alert"]');
    expect(alert?.textContent).toBe("That took too long. Please try again.Try again");
    act(() => button("Try again").click());
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

describe("the answers so far", () => {
  const criteria = [
    { id: "cpu", title: "CPU performance", definition: "How fast it runs code." },
    { id: "battery", title: "Battery life", definition: "How long it lasts." },
  ];
  const base: InterviewState = { ...initialInterview, phase: "asking", criteria };

  function panel(state: Partial<InterviewState>, onForget?: (id: string) => void) {
    const onChange = vi.fn<(id: string) => void>();
    render(<AnswersSoFar state={{ ...base, ...state }} onChange={onChange} onForget={onForget} />);
    return onChange;
  }

  function rowText(): string[] {
    return [...document.querySelectorAll("#answers-list > ul > li")].map(
      (li) => li.textContent ?? "",
    );
  }

  it("with nothing yet, says answers will appear, and opens and shuts on a phone", () => {
    panel({});
    expect(document.getElementById("answers-list")?.textContent).toBe(
      "Your answers will appear here.",
    );
    const toggle = button("Answers so far (0)");
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(document.getElementById("answers-list")?.className).toContain("hidden");
    act(() => toggle.click());
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(document.getElementById("answers-list")?.className).toContain("block");
    expect(toggle.querySelector("svg")?.getAttribute("class")).toContain("rotate-180");
    act(() => toggle.click());
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
  });

  it("a reply on its way shows as pending, with no Change until it lands", () => {
    panel({
      phase: "sending",
      answers: { battery: { status: "answered", value: "High" } },
      pending: { criterionId: "cpu", text: "Medium", revise: false },
      step,
    });
    expect(rowText()).toEqual(["CPU performanceMediumPending", "Battery lifeHighAnsweredChange"]);
    expect(button("Change Battery life").disabled).toBe(true); // locked while sending
  });

  it("a skip on its way says Skipping", () => {
    panel({
      phase: "error",
      pending: { criterionId: "cpu", text: null, revise: false },
      step,
    });
    expect(rowText()).toEqual(["CPU performanceSkippingPending"]);
  });

  it("the question being asked has no Change; once finished, every answer has one", () => {
    const answers = {
      cpu: { status: "answered" as const, value: "High" },
      battery: { status: "skipped" as const, value: null },
    };
    const onChange = panel({ answers, step });
    expect(findButton("Change CPU performance")).toBeUndefined();
    act(() => button("Answer now: Battery life").click());
    expect(onChange).toHaveBeenCalledWith("battery");
    panel({ answers, step, phase: "finished" });
    expect(button("Change CPU performance").disabled).toBe(false);
  });

  it("Forget forgets a remembered preference, but waits while a reply is pending", () => {
    const onForget = vi.fn<(id: string) => void>();
    const remembered = [
      {
        preferenceId: "pref-1",
        kind: "weight" as const,
        text: "Weight: Very important",
        criterionId: null,
        since: "2026-11-14",
      },
    ];
    panel({ remembered }, onForget);
    const section = document.querySelector('[aria-labelledby="also-remembered"]');
    expect(section?.textContent).toContain("Weight: Very important");
    expect(document.getElementById("answers-list")?.querySelector(":scope > ul")).toBeNull();
    act(() => button("Forget Weight: Very important").click());
    expect(onForget).toHaveBeenCalledWith("pref-1");
    panel(
      {
        remembered,
        phase: "error",
        pending: { criterionId: "cpu", text: "High", revise: false },
        step,
      },
      onForget,
    );
    expect(button("Forget Weight: Very important").disabled).toBe(true);
  });

  it("without a way to forget, no Forget button", () => {
    panel({
      remembered: [
        {
          preferenceId: "pref-2",
          kind: "exclusion",
          text: "Never Zenith",
          criterionId: null,
          since: "2026-11-14",
        },
      ],
    });
    expect(document.body.textContent).toContain("Never Zenith");
    expect(findButton("Forget Never Zenith")).toBeUndefined();
  });
});

describe("the answer box", () => {
  function composer(props: { value?: string; busy?: boolean; disabled?: boolean } = {}) {
    const onChange = vi.fn<(v: string) => void>();
    const onSend = vi.fn();
    render(
      <Composer
        value={props.value ?? ""}
        onChange={onChange}
        onSend={onSend}
        busy={props.busy ?? false}
        disabled={props.disabled ?? false}
      />,
    );
    const box = document.getElementById("answer-input") as HTMLTextAreaElement;
    return { onChange, onSend, box };
  }

  it("passes on what is typed", () => {
    const { box, onChange } = composer();
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
    act(() => {
      setter.call(box, "Mostly coding");
      box.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(onChange).toHaveBeenCalledWith("Mostly coding");
  });

  it("Enter sends; Shift + Enter, another key and a word being composed do not", () => {
    const { box, onSend } = composer({ value: "High" });
    expect(key(box, { key: "Enter", shiftKey: true }).defaultPrevented).toBe(false);
    key(box, { key: "a" });
    key(box, { key: "Enter", isComposing: true });
    key(box, { key: "Enter", keyCode: 229 });
    expect(onSend).not.toHaveBeenCalled();
    expect(key(box, { key: "Enter" }).defaultPrevented).toBe(true);
    expect(onSend).toHaveBeenCalledTimes(1);
  });

  it("while busy, Enter sends nothing and the box is read-only", () => {
    const { box, onSend } = composer({ value: "High", busy: true });
    expect(key(box, { key: "Enter" }).defaultPrevented).toBe(true);
    expect(onSend).not.toHaveBeenCalled();
    expect(box.readOnly).toBe(true);
    expect(box.getAttribute("aria-disabled")).toBe("true");
    expect(button("Send").disabled).toBe(true);
  });

  it("Send sends a reply with words in it, never an empty one", () => {
    const { onSend } = composer({ value: "   " });
    expect(button("Send").disabled).toBe(true);
    act(() => {
      button("Send").form!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    });
    expect(onSend).not.toHaveBeenCalled();
    rerender(
      <Composer value="High" onChange={() => {}} onSend={onSend} busy={false} disabled={false} />,
    );
    act(() => button("Send").click());
    expect(onSend).toHaveBeenCalledTimes(1);
  });

  it("is switched off when the interview can't take a reply", () => {
    const { box } = composer({ value: "High", disabled: true });
    expect(box.disabled).toBe(true);
    expect(button("Send").disabled).toBe(true);
  });

  it("counts characters near the limit, and marks the limit", () => {
    const host = composer({ value: "a".repeat(ANSWER_COUNTER_FROM - 1) });
    expect(host.box.form?.querySelector('[aria-live="polite"]')).toBeNull();
    rerender(
      <Composer
        value={"a".repeat(ANSWER_COUNTER_FROM)}
        onChange={() => {}}
        onSend={() => {}}
        busy={false}
        disabled={false}
      />,
    );
    const counter = () => document.querySelector('form [aria-live="polite"]');
    expect(counter()?.textContent).toBe(`${ANSWER_COUNTER_FROM} / ${MAX_ANSWER_LENGTH}`);
    expect(counter()?.className).toContain("text-muted-foreground");
    rerender(
      <Composer
        value={"a".repeat(MAX_ANSWER_LENGTH)}
        onChange={() => {}}
        onSend={() => {}}
        busy={false}
        disabled={false}
      />,
    );
    expect(counter()?.textContent).toBe(`${MAX_ANSWER_LENGTH} / ${MAX_ANSWER_LENGTH}`);
    expect(counter()?.className).toContain("text-destructive");
  });

  it("scrolls itself into view a moment after it is focused, above a phone's keyboard", () => {
    vi.useFakeTimers();
    const scroll = vi.fn();
    const { box } = composer();
    box.scrollIntoView = scroll;
    act(() => box.focus());
    expect(scroll).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(250));
    expect(scroll).toHaveBeenCalledWith({ block: "nearest" });
  });
});

describe("the finished card", () => {
  it("shows the counts and links to the brief, with no last words or skipped list by default", () => {
    const host = render(
      <Completion sessionId={SID} counts={{ answered: 4, skipped: 1, remembered: 2 }} />,
    );
    expect(host.querySelector("h2")?.textContent).toBe("Your brief is ready");
    expect([...host.querySelectorAll("dl > div")].map((d) => d.textContent)).toEqual([
      "Answered4",
      "Skipped1",
      "Remembered2",
    ]);
    expect(host.querySelector("h2 + p")).toBeNull();
    expect(host.textContent).not.toContain("Skipped questions");
    const link = [...host.querySelectorAll("a")].find((a) => a.textContent === "Review your brief");
    expect(link?.getAttribute("href")).toBe(`/s/${SID}/brief`);
  });

  it("says the backend's last words, and each skipped question can be answered now", () => {
    const onAnswer = vi.fn<(id: string) => void>();
    const host = render(
      <Completion
        sessionId={SID}
        counts={{ answered: 3, skipped: 1, remembered: 0 }}
        message="Thanks, that's everything I need."
        skipped={[{ id: "battery", title: "Battery life" }]}
        onAnswer={onAnswer}
      />,
    );
    expect(host.querySelector("h2 + p")?.textContent).toBe("Thanks, that's everything I need.");
    expect(host.querySelector('[aria-labelledby="skipped-title"]')?.textContent).toContain(
      "Battery life",
    );
    act(() => button("Answer now: Battery life").click());
    expect(onAnswer).toHaveBeenCalledWith("battery");
  });

  it("lists no skipped questions when they can't be answered from here", () => {
    const host = render(
      <Completion
        sessionId={SID}
        counts={{ answered: 3, skipped: 1, remembered: 0 }}
        skipped={[{ id: "battery", title: "Battery life" }]}
      />,
    );
    expect(host.textContent).not.toContain("Skipped questions");
  });
});

describe("the interview's other screens", () => {
  it("a search not found says so and starts again", () => {
    const host = render(<MissingSession />);
    expect(host.querySelector("h1")?.textContent).toBe("We couldn't find this search");
    const link = host.querySelector("a");
    expect(link?.textContent).toBe("Describe what you need");
    expect(link?.getAttribute("href")).toBe("/research");
  });

  it("while the session is read, a busy loading status", () => {
    const host = render(<PageLoading />);
    const status = host.querySelector('[role="status"]');
    expect(status?.getAttribute("aria-label")).toBe("Loading");
    expect(status?.getAttribute("aria-busy")).toBe("true");
  });
});
