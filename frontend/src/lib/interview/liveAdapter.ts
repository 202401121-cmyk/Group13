/**
 * The live InterviewService. The backend keeps the interview (docs/api/presearch.md): criteria come from
 * POST /{id}/criteria, and each turn is POST /{id}/interview/start, /reply or /back. This file is the only
 * place the backend's CriteriaSet and InterviewStep become the screens' Criterion, Step and Answers.
 * Values the backend does not send (a criterion's tip, which criterion depends on which) stay empty.
 *
 * Every reply names its question (question_id), so a retry can never answer the next question. When the
 * backend refuses a reply as out of date (409), the screen catches up from GET /{id} instead of failing.
 *
 * The rubric editor (US-09, US-10) reads the rubric from GET /{id}, saves edits through POST /{id}/rubric (whose
 * X-Rubric-Note header carries a sentence to show) and reads leave-outs from words through POST /exclusions/parse.
 *
 * What a signed-in shopper's interview remembers (US-06) comes with every step, and POST /{id}/interview/forget
 * forgets one for the session.
 */
import { ApiError, MESSAGES, SESSION_ID_PATTERN, TIMEOUTS, type ApiClient } from "@/lib/api/client";
import { checkContract } from "@/lib/api/schemas";
import type { RubricItem, WeightOrigin } from "@/lib/results/types";
import { keyInWords } from "@/lib/text";
import type { CriteriaSet } from "@/types/contracts/CriteriaSet";
import type { InterviewState, InterviewStep, Rubric } from "@/types/contracts/InterviewStep";
import type { ReplyRequest } from "@/types/contracts/ReplyRequest";
import type { RubricEdit, RubricEditRequest } from "@/types/contracts/RubricEditRequest";
import { ALREADY_ANSWERED } from "./questions";
import { exactFromAnswer, levelOf } from "./roughLevels";
import type {
  Answers,
  CriteriaResult,
  Criterion,
  EditableRubric,
  ExclusionView,
  InterviewService,
  RememberedView,
  RubricEditView,
  Step,
  Turn,
  TurnInput,
} from "./types";

/** The reply the backend reads as "skip this question" (backend/app/interview/answers.py). */
export const SKIP_REPLY = "Skip";

export function criteriaFromSet(set: CriteriaSet): CriteriaResult {
  return {
    criteria: set.criteria.map((c) => ({
      id: c.key,
      title: c.label,
      definition: c.definition,
      lowerIsBetter: c.direction === "lower_is_better",
      valueForMoney: c.is_value_for_money,
    })),
    fallback: set.source === "fallback",
  };
}

export function viewStep(step: InterviewStep): Step {
  const q = step.question;
  return {
    kind: step.kind,
    criterionId: q?.criterion_key ?? null,
    questionId: q?.id ?? null,
    question: q?.text ?? null,
    note: step.message,
    why: q?.why_asking ?? null,
    // The screen has its own Skip button, which sends SKIP_REPLY.
    replies: (q?.quick_replies ?? []).filter(
      (r) => r.trim().toLowerCase() !== SKIP_REPLY.toLowerCase(),
    ),
    // A backend that sends no terms explains nothing: an empty list, never an invented one.
    terms: (q?.terms ?? []).map((t) => ({ term: t.term, explanation: t.explanation })),
  };
}

/** Every question the backend has settled, keyed by criterion. A pending question has no answer yet. */
export function answersFromState(state: InterviewState): Answers {
  const answers: Answers = {};
  for (const entry of state.history) {
    const key = entry.question.criterion_key;
    if (entry.status === "answered") answers[key] = { status: "answered", value: entry.reply_text };
    else if (entry.status === "skipped") answers[key] = { status: "skipped", value: null };
    else if (entry.status === "remembered") {
      const memory = state.remembered.find((r) => r.criterion_key === key);
      answers[key] = { status: "remembered", value: memory?.text ?? entry.reply_text };
    }
  }
  return answers;
}

const DAY_MS = 86_400_000;

/**
 * The day a remembered preference is from: its age in whole days before now, as yyyy-mm-dd in the shopper's own time
 * zone. The backend sends whole days only, so the day can be one off (a gap listed for the contract owners).
 */
export function rememberedSince(ageDays: number, now = Date.now()): string {
  const day = new Date(now - Math.max(0, ageDays) * DAY_MS);
  const two = (n: number) => String(n).padStart(2, "0");
  return `${day.getFullYear()}-${two(day.getMonth() + 1)}-${two(day.getDate())}`;
}

/** What the interview remembers, as the screen shows it, best first as the backend sends it. */
export function rememberedFrom(state: InterviewState, now = Date.now()): RememberedView[] {
  return state.remembered.map((r) => ({
    preferenceId: r.preference_id,
    kind: r.kind,
    text: r.text,
    criterionId: r.criterion_key,
    since: rememberedSince(r.age_days, now),
  }));
}

const ORIGINS: Record<string, WeightOrigin | undefined> = {
  answered: "answer",
  remembered: "remembered",
  default: "standard",
  skipped: "standard", // a skipped question keeps the standard weight, as in mock mode
  manual: "manual", // set by the shopper in the rubric editor (US-09)
};

/** The backend's weights. `weight` is the share the backend really uses, so the percentages match it. */
export function rubricItems(rubric: Rubric, criteria: Criterion[]): RubricItem[] {
  return rubric.weights.map((w) => ({
    criterionId: w.key,
    title: criteria.find((c) => c.id === w.key)?.title ?? keyInWords(w.key),
    weight: w.normalized,
    origin: ORIGINS[w.origin],
  }));
}

/** The backend's rubric as the editor shows it: each rule in the shopper's words, each weight with its title. */
export function editableRubric(rubric: Rubric, title: (key: string) => string): EditableRubric {
  return {
    rules: rubric.hard_rules.map((r) => ({ id: r.id, words: r.source_text, active: r.active })),
    weights: rubric.weights.map((w) => ({
      key: w.key,
      title: title(w.key),
      weight: w.weight,
      share: w.normalized,
      origin: ORIGINS[w.origin],
    })),
    exclusions: rubric.exclusions.map(viewExclusion),
  };
}

function viewExclusion(e: {
  kind: ExclusionView["kind"];
  value: string;
  always?: boolean;
}): ExclusionView {
  return {
    kind: e.kind,
    value: e.value,
    /* v8 ignore next -- unreachable: the contract makes always required on every exclusion */
    always: e.always ?? false,
  };
}

/** One edit as the rubric route takes it: exactly the fields of its kind (docs/frontend-api.md). */
export function wireEdit(edit: RubricEditView): RubricEdit {
  switch (edit.kind) {
    case "switch_rule":
      return { kind: edit.kind, rule_id: edit.ruleId, active: edit.active };
    case "set_weight":
      return { kind: edit.kind, criterion_key: edit.key, weight: edit.weight };
    case "add_exclusion":
    case "remove_exclusion":
      return { kind: edit.kind, exclusion: { ...edit.exclusion } };
  }
}

/** True when going back changed or cleared an answer to a different question. */
export function laterChanged(before: Answers, after: Answers, revised: string): boolean {
  return Object.entries(before).some(
    ([key, was]) =>
      key !== revised && (after[key]?.status !== was.status || after[key]?.value !== was.value),
  );
}

/**
 * The backend's id for a criterion's question, from the last state it sent, else its naming rule. A turn
 * normally carries the id itself; this covers "Go back", which is local, and a tab reloaded mid-interview.
 */
function questionId(criterionId: string, last: InterviewState | undefined): string {
  const asked = last?.history.find((e) => e.question.criterion_key === criterionId);
  return (
    asked?.question.id ??
    "q_" +
      criterionId
        .toLowerCase()
        .replace(/[^a-z0-9_]/g, "_")
        .slice(0, 40)
  );
}

/**
 * What a reply sends: its level from the shared table or its number, never both, and other words or a skip send neither.
 * Worked out from the reply's words here alone, so a button, a number key, the exact box and typing all send the same.
 */
export function replyBody(t: Turn, question_id: string): ReplyRequest {
  const body: ReplyRequest = { reply_text: t.text ?? SKIP_REPLY, question_id };
  if (t.text === null) return body;
  const exact = exactFromAnswer(t.text);
  if (exact !== null) return { ...body, exact_weight: exact };
  const level = levelOf(t.text);
  return level ? { ...body, level } : body;
}

/** Already open: reworded while being changed, or reopened by a try whose reply never arrived. The backend refuses to reopen one. */
function isOpen(last: InterviewState | undefined, question_id: string): boolean {
  return last?.history.find((e) => e.question.id === question_id)?.status === "pending";
}

function checkedSessionId(sessionId: string | undefined): string {
  if (!sessionId || !SESSION_ID_PATTERN.test(sessionId))
    throw new ApiError("expired", MESSAGES.expired);
  return sessionId;
}

export function createLiveInterviewService(client: ApiClient): InterviewService {
  const lastState = new Map<string, InterviewState>();
  const opts = { timeoutMs: TIMEOUTS.step };
  /** Each session's criterion titles, by key, for the rubric editor. */
  const titles = new Map<string, Map<string, string>>();
  const titleIn = (sessionId: string) => (key: string) =>
    titles.get(sessionId)?.get(key) ?? keyInWords(key);

  async function step(sessionId: string, path: string, body?: unknown): Promise<InterviewStep> {
    const raw = await client.post(`/api/presearch/${sessionId}/interview/${path}`, body, opts);
    const checked = await checkContract("InterviewStep", raw);
    lastState.set(sessionId, checked.state);
    return checked;
  }

  /** The step the backend is on now, or null when this session has no interview to show. */
  async function latestStep(sessionId: string): Promise<InterviewStep | null> {
    const raw = await client.get(`/api/presearch/${sessionId}`, opts);
    const { interview_step: latest } = await checkContract("PresearchSession", raw);
    if (latest) lastState.set(sessionId, latest.state);
    return latest;
  }

  /**
   * Reopens a question to change it. Refused because it is open already, the reply can simply go ahead: null. Refused
   * because the interview has moved on, this is the step it is on now.
   */
  async function reopen(sessionId: string, question_id: string): Promise<InterviewStep | null> {
    try {
      await step(sessionId, "back", { question_id });
      return null;
    } catch (e) {
      const latest =
        e instanceof ApiError && e.kind === "conflict" ? await latestStep(sessionId) : null;
      if (!latest) throw e;
      return isOpen(latest.state, question_id) ? null : latest;
    }
  }

  return {
    async getCriteria(_brief, sessionId) {
      const id = checkedSessionId(sessionId);
      const raw = await client.post(`/api/presearch/${id}/criteria`, undefined, opts);
      return criteriaFromSet(await checkContract("CriteriaSet", raw));
    },
    async turn(input: TurnInput) {
      const id = checkedSessionId(input.sessionId);
      const t = input.turn;
      let result: InterviewStep;
      let outOfDate = false;
      if (!t) {
        result = await step(id, "start");
      } else {
        const question_id = t.questionId ?? questionId(t.criterionId, lastState.get(id));
        try {
          // "Go back" is local until the next reply: then the backend reopens the question and takes the answer.
          const moved =
            t.revise && !isOpen(lastState.get(id), question_id)
              ? await reopen(id, question_id)
              : null;
          outOfDate = moved !== null;
          result = moved ?? (await step(id, "reply", replyBody(t, question_id)));
        } catch (e) {
          const latest =
            e instanceof ApiError && e.kind === "conflict" ? await latestStep(id) : null;
          if (!latest) throw e;
          result = latest;
          outOfDate = true;
        }
      }
      const answers = answersFromState(result.state);
      return {
        step: viewStep(result),
        answers,
        laterChanged:
          t?.revise && !outOfDate ? laterChanged(input.answers, answers, t.criterionId) : false,
        remembered: rememberedFrom(result.state),
        ...(outOfDate ? { notice: ALREADY_ANSWERED } : {}),
        ...(result.kind === "finished" && result.rubric
          ? { rubric: rubricItems(result.rubric, input.criteria) }
          : {}),
      };
    },
    async forget(input, preferenceId) {
      const id = checkedSessionId(input.sessionId);
      let result: InterviewStep;
      try {
        result = await step(id, "forget", { preference_id: preferenceId });
      } catch (e) {
        // A forget whose answer was lost has already happened: the backend then answers 404 (no longer remembered) or
        // 409. The step it is on now stands, so trying again never fails for good.
        const refused = e instanceof ApiError && (e.status === 404 || e.kind === "conflict");
        const latest = refused ? await latestStep(id).catch(() => null) : null;
        if (!latest || latest.state.remembered.some((r) => r.preference_id === preferenceId))
          throw e;
        result = latest;
      }
      return {
        step: viewStep(result),
        answers: answersFromState(result.state),
        laterChanged: false,
        remembered: rememberedFrom(result.state),
        ...(result.kind === "finished" && result.rubric
          ? { rubric: rubricItems(result.rubric, input.criteria) }
          : {}),
      };
    },
    async loadRubric(sessionId, seed) {
      const id = checkedSessionId(sessionId);
      const raw = await client.get(`/api/presearch/${id}`, opts);
      const session = await checkContract("PresearchSession", raw);
      const known = new Map(seed.items.map((i) => [i.criterionId, i.title]));
      for (const c of session.criteria?.criteria ?? []) known.set(c.key, c.label);
      titles.set(id, known);
      const rubric = session.interview_step?.rubric;
      return rubric ? editableRubric(rubric, titleIn(id)) : null;
    },
    async editRubric(sessionId, edits) {
      const id = checkedSessionId(sessionId);
      const body: RubricEditRequest = { edits: edits.map(wireEdit) as RubricEditRequest["edits"] };
      const { data, headers } = await client.postWithHeaders(
        `/api/presearch/${id}/rubric`,
        body,
        opts,
      );
      const checked = await checkContract("RubricEditResponse", data);
      return {
        rubric: editableRubric(checked.rubric, titleIn(id)),
        note: headers.get("X-Rubric-Note") || null,
      };
    },
    async parseExclusions(text) {
      const raw = await client.post("/api/presearch/exclusions/parse", { text }, opts);
      const checked = await checkContract("ExclusionParseResponse", raw);
      return {
        exclusions: checked.exclusions.map(viewExclusion),
        notUnderstood: checked.not_understood,
      };
    },
  };
}
