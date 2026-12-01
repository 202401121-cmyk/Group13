import { describe, expect, it } from "vitest";
import { fakeBackend, json, scripted } from "@/test/helpers/fakeBackend";
import { SID, asked, rubric, sessionWith, stepOf } from "@/test/helpers/interviewSteps";
import type { RememberedPreference } from "@/types/contracts/InterviewStep";
import { answersFromState, createLiveInterviewService, laterChanged } from "./liveAdapter";
import type { Brief } from "@/lib/request/types";
import type { RubricSeed, TurnInput } from "./types";

const brief: Brief = {
  product: "Laptop",
  usedFor: "coding",
  budget: null,
  region: "India",
  mustHaves: [],
  exclusions: [],
  source: "model",
};
const PREF = "00000000-0000-4000-9000-000000000002";
const weightMemory: RememberedPreference = {
  preference_id: PREF,
  kind: "weight",
  criterion_key: "weight",
  text: "Weight: Very important",
  age_days: 3,
} as RememberedPreference;
const input: TurnInput = { brief, criteria: [], answers: {}, sessionId: SID };

describe("answersFromState", () => {
  it("shows a remembered answer in the reply's words when the memory itself is not sent", () => {
    const state = stepOf("question", [asked("cpu_performance", "remembered", "High")]).state;
    expect(answersFromState(state)).toEqual({
      cpu_performance: { status: "remembered", value: "High" },
    });
  });
});

describe("laterChanged", () => {
  it("is true when another answer kept its status but changed its words", () => {
    expect(
      laterChanged(
        { a: { status: "answered", value: "High" }, b: { status: "answered", value: "Low" } },
        { a: { status: "answered", value: "Low" }, b: { status: "answered", value: "Low" } },
        "b",
      ),
    ).toBe(true);
  });

  it("is false when every other answer is the same", () => {
    const answers = { a: { status: "answered" as const, value: "High" } };
    expect(laterChanged(answers, { ...answers }, "b")).toBe(false);
  });
});

describe("live turn: going back fails", () => {
  it("passes on the backend's error when reopening the question fails, and sends no reply", async () => {
    const { client, calls } = fakeBackend(scripted(json(500, { detail: "boom" })));
    const failed = await createLiveInterviewService(client)
      .turn({
        ...input,
        turn: {
          criterionId: "cpu_performance",
          questionId: "q_cpu_performance",
          text: "Low",
          revise: true,
        },
      })
      .catch((e: unknown) => e);
    expect(failed).toMatchObject({ name: "ApiError", kind: "server" });
    expect(calls.map((c) => `${c.method} ${c.path.split("/").at(-1)}`)).toEqual(["POST back"]);
  });
});

describe("live forget", () => {
  it("gives the finished rubric when the forget finishes the interview", async () => {
    const done = stepOf("finished", [asked("cpu_performance", "answered", "High")]);
    const { client } = fakeBackend(scripted(json(200, done)));
    const r = await createLiveInterviewService(client).forget(
      {
        ...input,
        criteria: [{ id: "cpu_performance", title: "CPU speed", definition: "How fast." }],
      },
      PREF,
    );
    expect(r.step.kind).toBe("finished");
    expect(r.rubric?.map((i) => i.criterionId)).toEqual(rubric.weights.map((w) => w.key));
    expect(r.rubric?.[0]).toMatchObject({ criterionId: "cpu_performance", title: "CPU speed" });
  });

  it("takes the step the backend is on when a 409 shows the forget already happened", async () => {
    const now = stepOf("finished", [asked("cpu_performance", "answered", "High")]);
    const { client, calls } = fakeBackend(
      scripted(json(409, { detail: "Out of date." }), json(200, sessionWith(now))),
    );
    const r = await createLiveInterviewService(client).forget(input, PREF);
    expect(calls.map((c) => c.method)).toEqual(["POST", "GET"]);
    expect(r.step.kind).toBe("finished");
    expect(r.remembered).toEqual([]);
  });

  it("fails with the backend's error on a 409 when the preference is still remembered", async () => {
    const now = stepOf("question", [], { key: "weight", remembered: [weightMemory] });
    const { client } = fakeBackend(
      scripted(json(409, { detail: "Out of date." }), json(200, sessionWith(now))),
    );
    const failed = await createLiveInterviewService(client)
      .forget(input, PREF)
      .catch((e: unknown) => e);
    expect(failed).toMatchObject({ name: "ApiError", kind: "conflict", message: "Out of date." });
  });

  it("fails with the backend's error on a server error, without reading the session", async () => {
    const { client, calls } = fakeBackend(scripted(json(500, { detail: "boom" })));
    const failed = await createLiveInterviewService(client)
      .forget(input, PREF)
      .catch((e: unknown) => e);
    expect(failed).toMatchObject({ name: "ApiError", kind: "server" });
    expect(calls).toHaveLength(1);
  });

  it("fails with the first error when the session can't be read after a 404", async () => {
    const { client, calls } = fakeBackend(
      scripted(json(404, { detail: "Gone." }), json(500, { detail: "boom" })),
    );
    const failed = await createLiveInterviewService(client)
      .forget(input, PREF)
      .catch((e: unknown) => e);
    expect(failed).toMatchObject({ name: "ApiError", kind: "expired" });
    expect(calls.map((c) => c.method)).toEqual(["POST", "GET"]);
  });
});

describe("live rubric: titles", () => {
  const seed: RubricSeed = {
    brief,
    items: [{ criterionId: "cpu_performance", title: "CPU speed", weight: 8, origin: "answer" }],
  };

  it("names weights from the seed alone when the session has no criteria", async () => {
    const finished = stepOf("finished", [asked("cpu_performance", "answered", "High")]);
    const { client } = fakeBackend(
      scripted(json(200, { ...sessionWith(finished), criteria: null })),
    );
    const loaded = await createLiveInterviewService(client).loadRubric(SID, seed);
    const titles = Object.fromEntries((loaded?.weights ?? []).map((w) => [w.key, w.title]));
    expect(titles["cpu_performance"]).toBe("CPU speed");
    expect(titles["battery_life"]).toBe("Battery life");
  });

  it("names weights from their keys when the rubric was never loaded", async () => {
    const { client } = fakeBackend(scripted(json(200, { rubric, note: null })));
    const answer = await createLiveInterviewService(client).editRubric(SID, [
      { kind: "set_weight", key: "cpu_performance", weight: 5 },
    ]);
    expect(answer.rubric.weights.find((w) => w.key === "cpu_performance")?.title).toBe(
      "Cpu performance",
    );
  });
});
