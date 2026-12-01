/**
 * "Here's what we understood" (US-02): every field of the brief, each with Edit or Add, its own small editor, the
 * checks on what is typed, and Start over that asks before throwing edits away. Rendered with React itself, as the
 * request page drives it; made-up requests only.
 */
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { Understanding } from "@/components/request/Understanding";
import type { Brief, FieldKey } from "@/lib/request/types";

const brief: Brief = {
  product: "Laptop",
  usedFor: "coding",
  budget: { min: 50000, max: 70000 },
  region: "India",
  mustHaves: ["at least 16 GB RAM", "backlit keys"],
  exclusions: ["refurbished"],
  source: "model",
};

const empty: Brief = {
  product: null,
  usedFor: null,
  budget: null,
  region: null,
  mustHaves: [],
  exclusions: [],
  source: "model",
};

let root: Root | null = null;

beforeAll(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  document.body.innerHTML = "";
});

type Props = Parameters<typeof Understanding>[0];

/** Draws the screen; `again` redraws it with new props, as the page does when the shopper edits. */
function draw(overrides: Partial<Props> = {}) {
  const props: Props = {
    brief,
    editingField: null,
    saving: false,
    saveError: null,
    edited: false,
    onEdit: vi.fn<(f: FieldKey) => void>(),
    onCancel: vi.fn(),
    onSave: vi.fn<(b: Brief) => void>(),
    onConfirm: vi.fn(),
    onStartOver: vi.fn(),
    ...overrides,
  };
  const paint = (p: Props) => act(() => root!.render(<Understanding {...p} />));
  if (!root) {
    const host = document.body.appendChild(document.createElement("div"));
    root = createRoot(host);
  }
  paint(props);
  return {
    props,
    again: (more: Partial<Props>) => {
      Object.assign(props, more);
      paint(props);
    },
  };
}

function rows(): [string, string][] {
  return [...document.querySelectorAll("dl > div")].map((d) => [
    d.querySelector("dt")?.textContent ?? "",
    d.querySelectorAll("dd")[0]?.textContent ?? "",
  ]);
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

function byLabel<T extends HTMLElement = HTMLInputElement>(text: string): T {
  const label = [...document.querySelectorAll("label")].find((l) => l.textContent?.trim() === text);
  const field = label && document.getElementById(label.htmlFor);
  if (!field) throw new Error(`no field labelled ${text}`);
  return field as T;
}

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

function key(field: HTMLElement, init: KeyboardEventInit) {
  const event = new KeyboardEvent("keydown", { bubbles: true, cancelable: true, ...init });
  act(() => {
    field.dispatchEvent(event);
  });
  return event;
}

function save() {
  act(() => button("Save").click());
}

function alertText(): string | undefined {
  return document.querySelector('[role="alert"]')?.textContent ?? undefined;
}

describe("what we understood", () => {
  it("shows every field, focuses the heading, and offers Edit on each", () => {
    draw();
    expect(document.activeElement?.textContent).toBe("Here's what we understood");
    expect(rows()).toEqual([
      ["Product", "Laptop"],
      ["Used for", "coding"],
      ["Budget", "₹50,000 – ₹70,000"],
      ["Region", "India"],
      ["Must-haves", "at least 16 GB RAM; backlit keys"],
      ["Leave out", "refurbished"],
    ]);
    expect(
      [...document.querySelectorAll("dl button")].map((b) => b.getAttribute("aria-label")),
    ).toEqual([
      "Edit product",
      "Edit use",
      "Edit budget",
      "Edit region",
      "Edit must-haves",
      "Edit exclusions",
    ]);
    expect(document.body.textContent).not.toContain("Our backup reader");
  });

  it("says what is missing, with Add, and when the backup reader filled it in", () => {
    draw({ brief: { ...empty, source: "fallback" } });
    expect(rows().map(([, v]) => v)).toEqual([
      "No product given",
      "No use given",
      "No budget given",
      "No region given",
      "No must-haves given",
      "None specified",
    ]);
    expect(button("Add budget").textContent).toBe("Add");
    expect(document.body.textContent).toContain(
      "Our backup reader filled this in. Please check it.",
    );
  });

  it("Edit opens that field; while one is open the others and Looks right wait", () => {
    const { props, again } = draw();
    act(() => button("Edit region").click());
    expect(props.onEdit).toHaveBeenCalledWith("region");
    again({ editingField: "region" });
    expect(findButton("Edit region")).toBeUndefined(); // its editor is open instead
    expect(button("Edit product").disabled).toBe(true);
    expect(button("Looks right").disabled).toBe(true);
    expect(byLabel("Region").value).toBe("India");
    expect(document.activeElement).toBe(byLabel("Region"));
  });

  it("closing an editor gives focus back to its Edit button", () => {
    const { again } = draw({ editingField: "usedFor" });
    again({ editingField: null });
    expect(document.activeElement).toBe(button("Edit use"));
  });

  it("Looks right confirms the brief", () => {
    const { props } = draw();
    act(() => button("Looks right").click());
    expect(props.onConfirm).toHaveBeenCalledTimes(1);
  });

  it("Start over with nothing edited starts over at once", () => {
    const { props } = draw();
    act(() => button("Start over").click());
    expect(props.onStartOver).toHaveBeenCalledTimes(1);
    expect(document.querySelector('[role="alertdialog"]')).toBeNull();
  });

  it("Start over after edits asks first; Keep my edits goes back", () => {
    const { props } = draw({ edited: true });
    act(() => button("Start over").click());
    expect(props.onStartOver).not.toHaveBeenCalled();
    const dialog = document.querySelector('[role="alertdialog"]');
    expect(dialog?.textContent).toContain("Discard your edits and start over?");
    expect(document.activeElement).toBe(button("Discard and start over"));
    act(() => button("Keep my edits").click());
    expect(document.querySelector('[role="alertdialog"]')).toBeNull();
    expect(button("Looks right")).toBeDefined();
    act(() => button("Start over").click());
    act(() => button("Discard and start over").click());
    expect(props.onStartOver).toHaveBeenCalledTimes(1);
  });
});

describe("editing one field", () => {
  it("a product is needed, and is saved trimmed", () => {
    const { props } = draw({ brief: empty, editingField: "product" });
    const box = byLabel("Product");
    expect(box.value).toBe("");
    save();
    expect(alertText()).toBe("⚠ Tell us what product you're shopping for.");
    expect(box.getAttribute("aria-invalid")).toBe("true");
    expect(box.getAttribute("aria-describedby")).toBe("product-error");
    expect(props.onSave).not.toHaveBeenCalled();
    type(box, "  Phone  ");
    save();
    expect(props.onSave).toHaveBeenCalledWith({ ...empty, product: "Phone" });
    expect(alertText()).toBeUndefined();
  });

  it("a use or a region left empty is saved as not given", () => {
    const { props, again } = draw({ editingField: "usedFor" });
    type(byLabel("Used for"), "   ");
    save();
    expect(props.onSave).toHaveBeenLastCalledWith({ ...brief, usedFor: null });
    again({ brief: { ...brief, region: null }, editingField: null });
    again({ editingField: "region" });
    const region = byLabel("Region");
    expect(region.value).toBe("");
    type(region, " Gujarat ");
    save();
    expect(props.onSave).toHaveBeenLastCalledWith({ ...brief, region: "Gujarat" });
  });

  it("a budget opens with its amounts, regroups what is typed, and is checked before saving", () => {
    const { props, again } = draw();
    again({ editingField: "budget" }); // opened from its Edit button, as the shopper does
    const from = byLabel("From");
    const upTo = byLabel("Up to");
    expect([from.value, upTo.value]).toEqual(["50,000", "70,000"]);
    expect(document.activeElement).toBe(from);
    expect(from.getAttribute("aria-describedby")).toBe("budget-help");
    type(from, "90000");
    expect(from.value).toBe("90,000");
    save();
    expect(alertText()).toBe("⚠ From can't be more than Up to.");
    expect(from.getAttribute("aria-invalid")).toBe("true");
    expect(upTo.getAttribute("aria-describedby")).toBe("budget-help budget-error");
    type(from, "");
    save();
    expect(props.onSave).toHaveBeenCalledWith({ ...brief, budget: { min: null, max: 70000 } });
  });

  it("an empty budget opens empty and asks for an amount", () => {
    const { props } = draw({ brief: empty, editingField: "budget" });
    expect([byLabel("From").value, byLabel("Up to").value]).toEqual(["", ""]);
    save();
    expect(alertText()).toBe("⚠ Enter a From or Up to amount.");
    expect(props.onSave).not.toHaveBeenCalled();
  });

  it("must-haves are one per line, blank lines dropped, each kept in the shopper's words", () => {
    const { props } = draw({ editingField: "mustHaves" });
    const box = byLabel<HTMLTextAreaElement>("Must-haves, one per line");
    expect(box.value).toBe("at least 16 GB RAM\nbacklit keys");
    type(box, " 16 GB RAM \n\n  light  \n");
    save();
    expect(props.onSave).toHaveBeenCalledWith({ ...brief, mustHaves: ["16 GB RAM", "light"] });
  });

  describe("leave-outs", () => {
    function chips(): string[] {
      return [...document.querySelectorAll('[aria-label="Things to leave out"] li')].map(
        (li) => li.textContent ?? "",
      );
    }

    it("Add puts a chip in, once; an empty Add says what to type", () => {
      draw({ editingField: "exclusions" });
      const box = byLabel("Add something to leave out");
      expect(chips()).toEqual(["refurbished"]);
      act(() => button("Add").click());
      expect(alertText()).toBe("⚠ Type something to leave out.");
      expect(box.getAttribute("aria-invalid")).toBe("true");
      expect(box.getAttribute("aria-describedby")).toBe("exclusions-error");
      type(box, " Zenith ");
      act(() => button("Add").click());
      expect(chips()).toEqual(["refurbished", "Zenith"]);
      expect(box.value).toBe("");
      expect(alertText()).toBeUndefined();
      type(box, "Zenith");
      act(() => button("Add").click());
      expect(chips()).toEqual(["refurbished", "Zenith"]); // not twice
    });

    it("Enter adds, but not while a word is being composed", () => {
      const { props } = draw({ editingField: "exclusions" });
      const box = byLabel("Add something to leave out");
      type(box, "Zenith");
      key(box, { key: "Enter", isComposing: true });
      expect(chips()).toEqual(["refurbished"]);
      key(box, { key: "a" });
      expect(chips()).toEqual(["refurbished"]);
      expect(key(box, { key: "Enter" }).defaultPrevented).toBe(true);
      expect(chips()).toEqual(["refurbished", "Zenith"]);
      expect(props.onSave).not.toHaveBeenCalled(); // Enter adds; it does not save
    });

    it("a chip can be removed, and the list goes when it is empty", () => {
      const { props } = draw({ editingField: "exclusions" });
      act(() => button("Remove refurbished").click());
      expect(document.querySelector('[aria-label="Things to leave out"]')).toBeNull();
      save();
      expect(props.onSave).toHaveBeenCalledWith({ ...brief, exclusions: [] });
    });

    it("Save keeps words still in the box, never twice", () => {
      const { props, again } = draw({ editingField: "exclusions" });
      type(byLabel("Add something to leave out"), " Zenith ");
      save();
      expect(props.onSave).toHaveBeenLastCalledWith({
        ...brief,
        exclusions: ["refurbished", "Zenith"],
      });
      again({ editingField: null });
      again({ editingField: "exclusions" });
      type(byLabel("Add something to leave out"), "refurbished");
      save();
      expect(props.onSave).toHaveBeenLastCalledWith(brief);
    });
  });

  it("Escape and Cancel close the editor without saving; other keys do not", () => {
    const { props } = draw({ editingField: "region" });
    const box = byLabel("Region");
    key(box, { key: "a" });
    expect(props.onCancel).not.toHaveBeenCalled();
    key(box, { key: "Escape" });
    expect(props.onCancel).toHaveBeenCalledTimes(1);
    act(() => button("Cancel").click());
    expect(props.onCancel).toHaveBeenCalledTimes(2);
    expect(props.onSave).not.toHaveBeenCalled();
  });

  it("while saving, says so and waits; a failed save says why", () => {
    const { again } = draw({ editingField: "region", saving: true });
    expect(button("Saving…").disabled).toBe(true);
    expect(button("Cancel").disabled).toBe(true);
    again({ saving: false, saveError: "We couldn't save that. Please try again." });
    expect(alertText()).toBe("⚠ We couldn't save that. Please try again.");
    expect(byLabel("Region").getAttribute("aria-describedby")).toBe("region-error");
    expect(button("Save").disabled).toBe(false);
  });
});
