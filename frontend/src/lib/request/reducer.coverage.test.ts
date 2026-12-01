import { describe, expect, it } from "vitest";
import { initialState, requestReducer, type RequestState } from "./reducer";
import type { Brief } from "./types";

const brief: Brief = {
  product: "Laptop",
  usedFor: "Coding",
  budget: { min: null, max: 70000 },
  region: "India",
  mustHaves: [],
  exclusions: [],
  source: "model",
};

const at = (over: Partial<RequestState>): RequestState => ({ ...initialState, ...over });

describe("request reducer: the follow-up answer", () => {
  it("ignores an answer while a request is still being read", () => {
    const s = at({ status: "submitting", submitted: "gift for mom" });
    expect(requestReducer(s, { type: "CLARIFY", answer: "Phone" })).toBe(s);
  });

  it("asks for a product when the answer is blank, and sends nothing", () => {
    const s = requestReducer(at({ status: "follow-up", submitted: "gift" }), {
      type: "CLARIFY",
      answer: "   ",
    });
    expect(s.status).toBe("follow-up");
    expect(s.inputError).toBe("Type the kind of product first.");
    expect(s.pending).toBeNull();
  });

  it("uses the typed text when nothing was submitted yet", () => {
    const s = requestReducer(at({ status: "follow-up", text: "  something for dad  " }), {
      type: "CLARIFY",
      answer: " Phone ",
    });
    expect(s.status).toBe("submitting");
    expect(s.pending).toEqual({ kind: "clarify", text: "something for dad", answer: "Phone" });
    expect(s.requestId).toBe(1);
  });
});

describe("request reducer: answers that arrive late", () => {
  it("drops an answer when no request is waiting", () => {
    const s = at({ status: "idle" });
    expect(requestReducer(s, { type: "RESOLVED", response: { kind: "understood", brief } })).toBe(
      s,
    );
  });

  it("drops a failure when no request is waiting", () => {
    const s = at({ status: "understood", brief });
    expect(requestReducer(s, { type: "FAILED", message: "x" })).toBe(s);
  });

  it("retries only from an error that kept its request", () => {
    const idle = at({ status: "idle" });
    expect(requestReducer(idle, { type: "RETRY" })).toBe(idle);
    const lost = at({ status: "error", pending: null, error: "x" });
    expect(requestReducer(lost, { type: "RETRY" })).toBe(lost);
  });
});

describe("request reducer: editing the brief", () => {
  it("cannot edit before there is a brief", () => {
    const s = at({ status: "idle" });
    expect(requestReducer(s, { type: "EDIT_FIELD", field: "budget" })).toBe(s);
  });

  it("cannot open another field while a save is in flight", () => {
    const s = at({ status: "saving", brief, editingField: "budget" });
    expect(requestReducer(s, { type: "EDIT_FIELD", field: "region" })).toBe(s);
  });

  it("starts a save only from editing", () => {
    const s = at({ status: "understood", brief });
    expect(requestReducer(s, { type: "SAVE_START" })).toBe(s);
    const editing = requestReducer(s, { type: "EDIT_FIELD", field: "budget" });
    expect(requestReducer(editing, { type: "SAVE_START" }).status).toBe("saving");
  });
});
