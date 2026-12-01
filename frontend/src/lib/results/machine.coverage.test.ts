/**
 * The research state machine's guards (US-12): an action that doesn't fit the state, or comes from another run,
 * leaves the state exactly as it was, so a late answer never overwrites a newer state.
 */
import { describe, expect, it } from "vitest";
import { researchReducer, type ResearchAction, type ResearchState } from "./machine";

const researching: ResearchState = {
  status: "researching",
  runId: 2,
  searchId: "srch_1",
  events: [],
  startedAt: 0,
  connection: "live",
  stopNote: null,
};
const stopping: ResearchState = { ...researching, status: "stopping", accepted: false };
const quiet: ResearchState = { ...researching, connection: "quiet" };
const starting: ResearchState = { status: "starting", runId: 2 };
const done: ResearchState = {
  status: "done",
  runId: 2,
  searchId: "srch_1",
  result: { products: [], leftOut: [], couldntCheck: [], saved: true, source: "mock" },
  stopCameTooLate: false,
};
const ready: ResearchState = { status: "briefReady", runId: 2 };
const running = (runId: number): ResearchAction => ({
  type: "RUNNING",
  runId,
  searchId: "s",
  startedAt: 0,
  events: [],
});

const ignored: [string, ResearchState, ResearchAction][] = [
  ["attaching while a run is going", researching, { type: "ATTACH", searchId: "srch_2" }],
  ["running from a state that isn't starting", researching, running(2)],
  ["running for another run", starting, running(1)],
  ["quiet for another run", researching, { type: "QUIET", runId: 1 }],
  ["quiet when already quiet", quiet, { type: "QUIET", runId: 2 }],
  ["check for another run", researching, { type: "CHECK", runId: 1 }],
  ["check with no stream open", starting, { type: "CHECK", runId: 2 }],
  ["fail once the run has ended", done, { type: "FAIL", runId: 2, kind: "server", message: null }],
  ["fail for another run", researching, { type: "FAIL", runId: 1, kind: "server", message: null }],
  ["timeout once the run has ended", done, { type: "TIMEOUT", runId: 2 }],
  ["timeout for another run", researching, { type: "TIMEOUT", runId: 3 }],
  ["stop while only starting", starting, { type: "STOP" }],
  ["stop while already stopping", stopping, { type: "STOP" }],
  ["stop accepted while researching", researching, { type: "STOP_ACCEPTED", runId: 2 }],
  ["stop accepted for another run", stopping, { type: "STOP_ACCEPTED", runId: 1 }],
  ["stop failed while researching", researching, { type: "STOP_FAILED", runId: 2 }],
  ["too late for another run", stopping, { type: "TOO_LATE", runId: 1 }],
  ["stopped for another run", researching, { type: "STOPPED", runId: 1 }],
  ["stopped once the run has ended", done, { type: "STOPPED", runId: 2 }],
  ["reset while a run is going", researching, { type: "RESET" }],
  ["reset while starting", starting, { type: "RESET" }],
];

describe("researchReducer ignores what doesn't fit", () => {
  it.each(ignored)("%s", (_name, state, action) => {
    expect(researchReducer(state, action)).toBe(state);
  });
});

describe("researchReducer still acts on what fits", () => {
  it("stops a run that is being read, resets a finished one and attaches from a ready one", () => {
    expect(researchReducer(researching, { type: "STOPPED", runId: 2 })).toEqual({
      status: "stopped",
      runId: 2,
      searchId: "srch_1",
    });
    expect(researchReducer(done, { type: "RESET" })).toEqual({ status: "briefReady", runId: 2 });
    expect(researchReducer(ready, { type: "ATTACH", searchId: "srch_9" })).toEqual({
      status: "attaching",
      runId: 3,
      searchId: "srch_9",
    });
  });
});
