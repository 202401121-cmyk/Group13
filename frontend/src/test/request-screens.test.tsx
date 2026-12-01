/**
 * The request page's own screens (US-01, US-02): the request box, the example chips, the waiting, error, follow-up and
 * examples screens, and the brief panel beside the interview. Rendered with React itself; made-up requests only.
 */
import { act, createRef, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { BriefPanel } from "@/components/request/BriefPanel";
import { ExampleChips } from "@/components/request/ExampleChips";
import { RequestForm } from "@/components/request/RequestForm";
import {
  Clarification,
  ErrorState,
  ExamplesState,
  Submitting,
} from "@/components/request/StatusScreens";
import { EXAMPLE_REQUESTS, MAX_REQUEST_LENGTH, type Brief } from "@/lib/request/types";

let root: Root | null = null;

beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
});

function render(element: ReactElement): HTMLElement {
  act(() => root?.unmount());
  document.body.innerHTML = "";
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  act(() => root!.render(element));
  return host;
}

function button(name: string): HTMLButtonElement {
  const found = [...document.querySelectorAll("button")].find(
    (b) => b.getAttribute("aria-label") === name || b.textContent?.trim() === name,
  );
  if (!found) throw new Error(`no button ${name}`);
  return found;
}

function byLabel<T extends HTMLElement = HTMLInputElement>(text: string): T {
  const label = [...document.querySelectorAll("label")].find((l) => l.textContent?.trim() === text);
  const field = label && document.getElementById(label.htmlFor);
  if (!field) throw new Error(`no field labelled ${text}`);
  return field as T;
}

/** Types into a field as a person would, so React sees the change. */
function type(field: HTMLInputElement | HTMLTextAreaElement, value: string) {
  const proto =
    field instanceof HTMLTextAreaElement
      ? HTMLTextAreaElement.prototype
      : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, "value")!.set!;
  act(() => {
    setter.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function key(field: HTMLElement, init: KeyboardEventInit & { keyCode?: number }): KeyboardEvent {
  const event = new KeyboardEvent("keydown", { bubbles: true, cancelable: true, ...init });
  act(() => {
    field.dispatchEvent(event);
  });
  return event;
}

function submit(form: HTMLFormElement) {
  act(() => {
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
}

describe("the request box", () => {
  function form(props: Partial<Parameters<typeof RequestForm>[0]> = {}) {
    const calls = {
      onChange: vi.fn<(text: string) => void>(),
      onSubmit: vi.fn<() => void>(),
      onPickExample: vi.fn<(text: string) => void>(),
    };
    const ref = createRef<HTMLTextAreaElement>();
    render(<RequestForm ref={ref} text="" error={null} {...calls} {...props} />);
    return { ...calls, ref, box: byLabel<HTMLTextAreaElement>("Your request") };
  }

  it("counts the characters and passes the box to the page, to focus it", () => {
    const { box, ref } = form({ text: "Laptop for coding" });
    expect(ref.current).toBe(box);
    expect(box.value).toBe("Laptop for coding");
    expect(document.getElementById("request-count")?.textContent).toBe("17 of 1,000 characters");
    expect(box.getAttribute("aria-invalid")).toBe("false");
    expect(box.getAttribute("aria-describedby")).toBe("request-count");
  });

  it("keeps a request to 1,000 characters", () => {
    const { box, onChange } = form();
    type(box, "a".repeat(MAX_REQUEST_LENGTH + 5));
    expect(onChange).toHaveBeenLastCalledWith("a".repeat(MAX_REQUEST_LENGTH));
  });

  it("Enter continues; Shift + Enter, another key or a word still being composed do not", () => {
    const { box, onSubmit } = form({ text: "Pram for a newborn" });
    expect(key(box, { key: "Enter", shiftKey: true }).defaultPrevented).toBe(false);
    key(box, { key: "a" });
    key(box, { key: "Enter", isComposing: true });
    key(box, { key: "Enter", keyCode: 229 });
    expect(onSubmit).not.toHaveBeenCalled();
    expect(key(box, { key: "Enter" }).defaultPrevented).toBe(true);
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("Continue sends the request", () => {
    const { onSubmit } = form({ text: "Pram for a newborn" });
    act(() => button("Continue").click());
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("says what is wrong, tied to the box", () => {
    const { box } = form({ error: "Tell us what you're shopping for." });
    expect(document.querySelector('[role="alert"]')?.textContent).toContain(
      "Tell us what you're shopping for.",
    );
    expect(box.getAttribute("aria-invalid")).toBe("true");
    expect(box.getAttribute("aria-describedby")).toBe("request-count request-error");
  });

  it("an example chip starts from that example", () => {
    const { onPickExample } = form();
    act(() => button(EXAMPLE_REQUESTS[1]).click());
    expect(onPickExample).toHaveBeenCalledWith(EXAMPLE_REQUESTS[1]);
  });
});

describe("the example chips", () => {
  it("list every example under the label given", () => {
    const onPick = vi.fn<(text: string) => void>();
    const host = render(<ExampleChips onPick={onPick} label="Try one of these" />);
    expect(host.querySelector("#examples-label")?.textContent).toBe("Try one of these");
    expect([...host.querySelectorAll("li button")].map((b) => b.textContent)).toEqual([
      ...EXAMPLE_REQUESTS,
    ]);
    act(() => button(EXAMPLE_REQUESTS[3]).click());
    expect(onPick).toHaveBeenCalledWith(EXAMPLE_REQUESTS[3]);
  });
});

describe("the request's status screens", () => {
  it("while reading, says so under the shopper's own words", () => {
    const host = render(<Submitting text="Earbuds for the gym" />);
    expect(host.textContent).toContain('You asked"Earbuds for the gym"');
    expect(host.querySelector('[role="status"]')?.textContent).toBe("Reading your request…");
  });

  it("an error says what went wrong, with Retry and Edit request", () => {
    const onRetry = vi.fn();
    const onEdit = vi.fn();
    render(
      <ErrorState
        text="Earbuds for the gym"
        message="We couldn't reach ShopSense."
        onRetry={onRetry}
        onEdit={onEdit}
      />,
    );
    expect(document.querySelector('[role="alert"]')?.textContent).toBe(
      "Something went wrong" + "We couldn't reach ShopSense.",
    );
    act(() => button("Retry").click());
    act(() => button("Edit request").click());
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(onEdit).toHaveBeenCalledTimes(1);
  });

  describe("a follow-up question", () => {
    const followUp = { question: "Which kind of pram?", options: ["Travel system", "Stroller"] };

    function clarify(error: string | null = null) {
      const onAnswer = vi.fn<(answer: string) => void>();
      const onEdit = vi.fn();
      render(
        <Clarification
          text="Pram for a newborn"
          followUp={followUp}
          error={error}
          onAnswer={onAnswer}
          onEdit={onEdit}
        />,
      );
      return { onAnswer, onEdit };
    }

    it("takes focus to the question, and an option answers it", () => {
      const { onAnswer } = clarify();
      expect(document.activeElement?.textContent).toBe("Which kind of pram?");
      expect(document.querySelector('[role="group"]')?.getAttribute("aria-label")).toBe(
        "Product type",
      );
      act(() => button("Stroller").click());
      expect(onAnswer).toHaveBeenCalledWith("Stroller");
    });

    it("Something else opens a box for the kind of product, sent as typed", () => {
      const { onAnswer } = clarify();
      expect(button("Something else").getAttribute("aria-expanded")).toBe("false");
      expect(document.getElementById("custom-kind")).toBeNull();
      act(() => button("Something else").click());
      expect(button("Something else").getAttribute("aria-expanded")).toBe("true");
      const box = byLabel("Type the kind of product");
      expect(box.getAttribute("aria-invalid")).toBe("false");
      expect(box.getAttribute("aria-describedby")).toBeNull();
      type(box, "Baby carrier");
      submit(box.form!);
      expect(onAnswer).toHaveBeenCalledWith("Baby carrier");
    });

    it("an answer that can't be used says why, tied to the box", () => {
      clarify("Tell us the kind of product.");
      act(() => button("Something else").click());
      const box = byLabel("Type the kind of product");
      expect(box.getAttribute("aria-invalid")).toBe("true");
      expect(box.getAttribute("aria-describedby")).toBe("custom-error");
      expect(document.getElementById("custom-error")?.textContent).toBe(
        "⚠ Tell us the kind of product.",
      );
    });

    it("the request can be changed instead", () => {
      const { onEdit, onAnswer } = clarify();
      act(() => button("Change my request instead").click());
      expect(onEdit).toHaveBeenCalledTimes(1);
      expect(onAnswer).not.toHaveBeenCalled();
    });
  });

  it("with no product to go on, offers the examples and focuses the heading", () => {
    const onPick = vi.fn<(text: string) => void>();
    const host = render(<ExamplesState onPick={onPick} />);
    expect(document.activeElement?.textContent).toBe(
      "We couldn't tell what kind of product you mean",
    );
    expect(host.querySelector("#examples-label")?.textContent).toBe("Examples");
    act(() => button(EXAMPLE_REQUESTS[0]).click());
    expect(onPick).toHaveBeenCalledWith(EXAMPLE_REQUESTS[0]);
  });
});

describe("the brief panel", () => {
  const brief: Brief = {
    product: "Laptop",
    usedFor: null,
    budget: { min: null, max: 70000 },
    region: "India",
    mustHaves: ["at least 16 GB RAM", "backlit keys"],
    exclusions: [],
    source: "model",
  };

  function rows(host: HTMLElement): [string, string][] {
    return [...host.querySelectorAll("dl > div")].map((d) => [
      d.querySelector("dt")?.textContent ?? "",
      d.querySelector("dd")?.textContent ?? "",
    ]);
  }

  it("before anything is understood, says details will appear", () => {
    const host = render(<BriefPanel brief={null} />);
    expect(host.querySelector("dl")).toBeNull();
    expect(host.textContent).toContain(
      "Nothing yet. Details appear here as we understand your request.",
    );
    expect(host.textContent).not.toContain("Comparing on");
  });

  it("lists the brief, with Not given for what is missing", () => {
    const host = render(<BriefPanel brief={brief} criteria={[]} />);
    expect(rows(host)).toEqual([
      ["Product", "Laptop"],
      ["Used for", "Not given"],
      ["Budget", "Up to ₹70,000"],
      ["Region", "India"],
      ["Must-haves", "at least 16 GB RAM; backlit keys"],
      ["Leave out", "Not given"],
    ]);
    expect(host.textContent).not.toContain("Comparing on"); // no criteria yet
  });

  it("lists the criteria with their status and value, and how many are settled", () => {
    const host = render(
      <BriefPanel
        brief={brief}
        criteria={[
          { id: "cpu", title: "CPU performance", status: "answered", value: "High" },
          { id: "battery", title: "Battery life", status: "not-asked", value: null },
        ]}
        progress={{ settled: 1, total: 2 }}
      />,
    );
    expect(host.textContent).toContain("1 of 2 settled");
    const items = [...host.querySelectorAll("li")].map((li) => li.textContent);
    expect(items).toEqual(["CPU performanceHighAnswered", "Battery lifeNot asked yet"]);
  });

  it("leaves out the count when there is no progress to show", () => {
    const host = render(
      <BriefPanel
        brief={{ ...brief, mustHaves: [], exclusions: ["Zenith", "refurbished"] }}
        criteria={[{ id: "cpu", title: "CPU performance", status: "skipped", value: null }]}
      />,
    );
    expect(rows(host).slice(4)).toEqual([
      ["Must-haves", "Not given"],
      ["Leave out", "Zenith, refurbished"],
    ]);
    expect(host.textContent).toContain("Comparing on");
    expect(host.textContent).not.toContain("settled");
    expect(host.querySelector("li")?.textContent).toBe("CPU performanceSkipped");
  });
});
