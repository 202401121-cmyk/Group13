import { useEffect, useRef, useState } from "react";
import { createFileRoute, Link, useNavigate, useRouter } from "@tanstack/react-router";
import { ArrowRight, Loader2 } from "lucide-react";
import { PageShell } from "@/components/shopsense/PageShell";
import { PillButton } from "@/components/shopsense/ui";
import { pillButton } from "@/components/shopsense/pill-button";
import { MissingSession, PageLoading } from "@/components/interview/shared";
import { BriefSections } from "@/components/results/BriefSections";
import { SearchWaitNote } from "@/components/results/SearchWaitNote";
import { RubricEditor } from "@/components/rubric/RubricEditor";
import { researchInput } from "@/lib/results/view";
import { useInterview } from "@/lib/interview/useInterview";
import { interviewReducer, toInterviewSnapshot } from "@/lib/interview/reducer";
import { getInterviewService } from "@/lib/interview/service";
import { ApiError } from "@/lib/api/client";
import { rubricSaved } from "@/lib/interview/rubricSaves";
import type { EditableRubric, RubricSeed } from "@/lib/interview/types";
import type { Brief } from "@/lib/request/types";
import type { RubricItem } from "@/lib/results/types";
import { saveSession } from "@/lib/session/store";
import { rubricForBrief, weightRows } from "@/lib/results/rubric";
import {
  leaveResearch,
  researchServiceInfo,
  startResearch,
  useResearch,
} from "@/lib/results/controller";
import { MOCK_SCENARIOS } from "@/lib/results/mockService";
import { useSearchWait } from "@/lib/results/searchWait";
import { inSentence } from "@/lib/text";

export const Route = createFileRoute("/s/$sessionId/brief")({
  head: () => ({
    meta: [
      { title: "Your brief — ShopSense" },
      {
        name: "description",
        content: "Check your shopping brief before ShopSense starts research.",
      },
      { property: "og:title", content: "Your brief — ShopSense" },
      { property: "og:description", content: "Check your shopping brief before research starts." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
      { name: "robots", content: "noindex" },
    ],
  }),
  component: BriefReview,
});

/** What the search starts from: the brief and weights as the shopper edited them, so the results say the same. */
function asEdited(
  brief: Brief,
  rubric: RubricItem[],
  edited: EditableRubric | null,
): [Brief, RubricItem[]] {
  if (!edited) return [brief, rubric];
  return [
    {
      ...brief,
      mustHaves: edited.rules.filter((r) => r.active).map((r) => r.words),
      exclusions: edited.exclusions.map((e) => e.value),
    },
    edited.weights.map((w) => ({
      criterionId: w.key,
      title: w.title,
      weight: w.weight,
      origin: w.origin,
    })),
  ];
}

/** When the results page's code is fetched, at the latest, after the brief is shown. */
const PRELOAD_RESULTS_AFTER_MS = 3_000;

function BriefReview() {
  const { sessionId } = Route.useParams();
  const navigate = useNavigate();
  const router = useRouter();
  const { session, ready, state } = useInterview(sessionId);
  const research = useResearch(sessionId);
  const [starting, setStarting] = useState(false);
  const [scenario, setScenario] = useState<string>("success");
  const [waiting, setWaiting] = useState(false);
  const edited = useRef<EditableRubric | null>(null);
  // The rubric to edit: loaded before the brief draws, so it shows complete and nothing moves (CLS).
  const [editable, setEditable] = useState<EditableRubric | "none" | { failed: string } | null>(
    null,
  );
  const info = researchServiceInfo();
  // Over the search limit (US-47), "Start research" waits for the backend's Retry-After.
  const wait = useSearchWait();
  const rubricNow = ready && state ? rubricForBrief(state, !info.isMock) : null;
  const seedRef = useRef<RubricSeed | null>(null);
  seedRef.current = session && rubricNow ? { brief: session.brief, items: rubricNow } : null;
  const hasRubric = rubricNow !== null;

  // Fetch the results page's code while the shopper reads the brief. Otherwise, on a slow connection,
  // "Start research" waits for it and the page then jumps well after the tap (CLS). The brief's first paint
  // doesn't need it (S5-12, D-45), so it is fetched once the shopper first acts on the page, or after 3 s.
  useEffect(() => {
    const events = ["pointerdown", "keydown", "touchstart"] as const;
    let done = false;
    const stop = () => {
      clearTimeout(timer);
      for (const e of events) window.removeEventListener(e, preload);
    };
    const preload = () => {
      /* v8 ignore if -- unreachable: preload removes its listeners on its first call */
      if (done) return;
      done = true;
      stop();
      void router.preloadRoute({ to: "/s/$sessionId/results", params: { sessionId } }).catch(() => {
        /* a failed preload only means the page loads on click, as before */
      });
    };
    for (const e of events) window.addEventListener(e, preload, { passive: true });
    const timer = setTimeout(preload, PRELOAD_RESULTS_AFTER_MS);
    return () => {
      done = true;
      stop();
    };
  }, [router, sessionId]);

  useEffect(() => {
    const seed = seedRef.current;
    if (!hasRubric || !seed) return;
    let alive = true;
    setEditable(null);
    getInterviewService()
      .loadRubric(sessionId, seed)
      .then((loaded) => {
        if (alive) setEditable(loaded ?? "none");
      })
      .catch((e: unknown) => {
        if (alive) setEditable({ failed: e instanceof ApiError ? e.message : "" });
      });
    return () => {
      alive = false;
    };
  }, [hasRubric, sessionId]);

  if (session === null)
    return (
      <PageShell>
        <MissingSession />
      </PageShell>
    );
  if (!session || !ready || (hasRubric && editable === null))
    return (
      <PageShell>
        <PageLoading />
      </PageShell>
    );

  const category = inSentence(session.brief.product ?? "product");
  // Live mode shows the backend's own weights, which exist only once the interview is finished.
  const rubric = rubricForBrief(state, !info.isMock);
  const rows = weightRows(rubric ?? []);

  function change(criterionId: string) {
    /* v8 ignore if -- unreachable: change is made only after the no-session return */
    if (!session) return;
    const next = interviewReducer(state, { type: "GO_BACK", criterionId });
    saveSession({ ...session, interview: toInterviewSnapshot(next) });
    void navigate({ to: "/s/$sessionId/questions", params: { sessionId } });
  }

  async function start() {
    /* v8 ignore if -- unreachable: start is made only after the no-session return, and Start is disabled while starting */
    if (!session || starting || !rubric) return;
    setStarting(true);
    // The shopper's last change to the brief reaches the backend before the search reads it (US-09). If it failed,
    // the editor has said so and put back what is saved: the shopper looks before starting.
    const slow = setTimeout(() => setWaiting(true), 400);
    const saved = await rubricSaved(sessionId);
    clearTimeout(slow);
    setWaiting(false);
    if (!saved) {
      setStarting(false);
      return;
    }
    // A run being stopped or read again isn't the search the shopper is asking for now. One that is simply
    // still going is left alone, and the results page shows it.
    if (research.status === "stopping" || research.status === "attaching") {
      void leaveResearch(sessionId);
    }
    const [brief, items] = asEdited(session.brief, rubric, edited.current);
    startResearch(researchInput(sessionId, brief, items, info.isMock ? scenario : undefined));
    saveSession({ ...session, stage: "research" });
    // Paint the busy button first, then draw the results page in the next frame. The results page's code
    // is already loaded, so drawing it inside this tap made the tap's response slow (INP).
    requestAnimationFrame(() => {
      setTimeout(() => void navigate({ to: "/s/$sessionId/results", params: { sessionId } }), 0);
    });
  }

  return (
    <PageShell>
      <div className="relative">
        <section className="relative mx-auto max-w-[760px] px-5 pb-20 pt-14 sm:px-6 md:pt-20">
          <p className="eyebrow">Step 3 of 3</p>
          <h1 className="mt-5 break-words font-serif text-[2.5rem] leading-[1.1] tracking-[-0.02em] text-foreground md:text-[3.5rem]">
            Your brief for a {category}
          </h1>
          <p className="mt-4 text-lg leading-relaxed text-muted-foreground">
            Check this before we start. Research takes up to 2½ minutes.
          </p>

          <div className="mt-10">
            {rubric && editable && typeof editable === "object" && !("failed" in editable) ? (
              // Must-haves, weights and leave-outs, each editable (US-09, US-10).
              <RubricEditor
                key={sessionId}
                sessionId={sessionId}
                seed={{ brief: session.brief, items: rubric }}
                initial={editable}
                onChangeAnswer={change}
                onRubric={(r) => {
                  edited.current = r;
                }}
              />
            ) : (
              <>
                {editable && typeof editable === "object" && "failed" in editable && (
                  <p
                    role="alert"
                    className="mb-6 rounded-xl border border-destructive/40 bg-destructive/5 px-4 py-3 text-foreground"
                  >
                    We couldn't open your brief for editing. {editable.failed}
                  </p>
                )}
                <BriefSections brief={session.brief} rows={rows} onChange={change} />
              </>
            )}
          </div>

          {!rubric && (
            <p
              role="status"
              className="mt-8 rounded-xl border border-border bg-secondary px-4 py-3 text-foreground"
            >
              Finish the questions first. Then you'll see how much each one counts, and you can
              start the research.
            </p>
          )}

          {info.isMock && (
            <div className="mt-10 rounded-xl border border-dashed border-input bg-card p-5">
              <label htmlFor="scenario" className="text-sm font-semibold text-foreground">
                Preview scenario{" "}
                <span className="font-normal text-muted-foreground">
                  (mock data, no live search)
                </span>
              </label>
              <select
                id="scenario"
                value={scenario}
                onChange={(e) => setScenario(e.target.value)}
                className="mt-2 block min-h-11 w-full rounded-lg border border-input bg-background px-3 text-sm text-foreground focus-visible:outline-2 focus-visible:outline-ring"
              >
                {MOCK_SCENARIOS.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                  </option>
                ))}
              </select>
            </div>
          )}

          <p role="status" className={waiting ? "mt-8 text-sm text-muted-foreground" : undefined}>
            {waiting ? "Saving your last change…" : ""}
          </p>

          <SearchWaitNote seconds={wait} />

          <div className="mt-10 flex flex-col-reverse gap-3 border-t border-border pt-8 sm:flex-row sm:items-center sm:justify-between">
            <Link
              to="/s/$sessionId/questions"
              params={{ sessionId }}
              className={`${pillButton({ variant: "outline", size: "lg" })} min-h-11`}
            >
              Back to the questions
            </Link>
            <PillButton
              onClick={() => void start()}
              disabled={starting || !rubric || wait > 0}
              aria-busy={starting}
              size="lg"
              className="min-h-11"
            >
              {starting ? (
                <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden />
              ) : null}
              Start research
              {!starting && <ArrowRight className="h-4 w-4" aria-hidden />}
            </PillButton>
          </div>
        </section>
      </div>
    </PageShell>
  );
}
