# Repeat cache and speed (US-34, S5-7)

## The repeat cache

A search repeated within its limit answers from `backend/.cache/results/` (`backend/app/cache/results.py`, D-80).

- **Reused only when everything matches.** The key is:
  - the request's words, normalised (only case and runs of spaces don't count);
  - the category;
  - a hash of the whole rubric: every weight with its share, origin and uncertainty, the hard rules, the exclusions,
    the budget, the region and the use.

  For a signed-in shopper, a hash of their user id and of their stored preferences is added. So a changed weight,
  budget or rule misses, and so does another user. A guest never gets a signed-in shopper's result, nor the reverse.
- **What is kept:** the finished result as a saved search keeps it, with no Reddit text (`without_reddit_text`, D-53).
  The user id and the session are left out too; the user is known only by a hash of their id. Only a full, real
  result is kept: every stage ran as itself or had nothing to do, so never a partial or degraded one (a stage that fell
  back, timed out or failed), one where no model answered, sample data, or a hit.
- **For how long:** until `serve_limit()` from when its search finished, about 23 hours, not a full day (D-53). It is
  checked on every read, and the app's housekeeping sweeps the folder every ten minutes. A broken entry is deleted and
  the search runs.
- **A hit:**
  - It is a new search: a new id, the current request's session and owner, and `cached` true with `cached_at`.
  - It is saved as any search is. Its sources open from the citations it kept, as a saved search's do.
  - The results header says "From a search made at <time>".
  - Through the API it ends within 3 seconds, checked on 10 repeats by
    `backend/tests/unit/test_pipeline_result_cache.py`.
- **The switch:** `RESULT_CACHE=on|off` (default on). Off, every search runs.
- **Deleting an account** deletes every result kept for that user as well.
- **Never in the way:** any fault reading, serving or keeping an entry runs the search as usual (build rule 9).

## The speed run

`python -m evals.speed` (from `backend/`) runs briefs b01 to b20 of `backend/evals/briefs/twenty.yaml`, written by
people, through the app's own API. It adds each brief to `backend/evals/results/speed.json`.

- **What it records:**
  - each interview turn's time;
  - each stage's time;
  - the search's time from the post to its end;
  - one repeat's time, and whether it came from the cache.

  Times, statuses, stage names and brief ids only.
- **The interview:** a seeded shopper answers each question with a rough level, so a brief always gets the same
  answers.
- **The database:** off for the run, so nothing is saved and no session is created.
- **The budget:** before each brief it checks today's Serper count against the day cap. With less than 12 left it
  stops for the day, and the next run carries on (By-hand job 7). `usage.json` is only read.
- **The report** (`python -m evals.speed --report`, no call):
  - the share of turns within 5 seconds;
  - the share of searches within 120 seconds, counting only searches that ran. A refused or lost run, or a first
    search answered from the cache (a brief run again within the limit), is listed apart, never counted;
  - the slowest stage by median;
  - every search past 150 seconds (there must be none);
  - the repeats within 3 seconds.

## Typed turns (S6-8, US-34 criterion 1, US-39)

S5-7's 183 turns were all button answers. `python -m evals.speed --typed` (from `backend/`) times turns where the
shopper types the answer, so the classifier reads it (Groq only: the reply is private text).

- **The replies:** US-39's 70 made-up samples (`backend/tests/golden/interview/replies.json`, written by people), in a
  seeded order per brief, for b01 to b05. Each goes to the real interview route as text with no level.
- **The pace:** a shopper types, so each reply comes 10 seconds after the step before it. That gap is never timed.
- **Nothing else runs:** no search, and early research is off, so nothing goes to Serper. The run's guard lets out at
  most 120 model requests in a day, across all typed runs.
- **Each turn records:** its time, the sample's id and type, the reply type the interview read, who read it (code, the
  model, or the keyword fallback), the provider and model that answered, and each attempt's outcome. Never the
  reply's text.

Result on 30 November 2026, b01 to b05. The app was main at 6f3bc97, and the harness was this change's, then not yet
committed:

| Run | Turns measured | Within 5 s | Median | 90th percentile | Slowest | Read by Groq | Keyword fallback |
|---|---|---|---|---|---|---|---|
| Typed, 10 s apart | 56 | 100% | 0.899 s | 2.015 s | 4.032 s | 54 | 1 |
| Back to back, no gap | 48 | 100% | 0.016 s | 0.781 s | 1.234 s | 19 | 29 |

- **Typed, 10 s apart:**
  - 5 more turns, b05's last, are left out of the timing. The run's own 120-request budget refused them before they
    were sent (`budget_refused`).
  - For one turn, the slowest (4.032 s), the record can't tell who read it. The interview kept a reading, but no model
    call was logged in its turn, and code can't read its text. Most likely the keyword fallback read it.
  - The harness now stops before a turn the budget can't pay for. It reads code turns from the reply's own text,
    because the route marks code's readings "fallback" too. A turn's model calls are those logged until the next
    reply, so a late answer still counts for its own turn.
- **Back to back:** with no gap, the first 19 replies used Groq's per-minute room, and the keyword fallback read the
  rest at once. That is why that run's times are so short. No shopper types that fast.
- **Replies with no reply type (20 turns):** these are a question, an off-topic, an unclear reply, or a correction.
  The interview keeps no reading on the asked question for those. From now on, the harness takes the type from the
  next step's kind, and a correction from the question it changed. This run's 20 can't be relabelled, because its
  steps' kinds weren't recorded.
- **Not included:** early research was off (the run sends nothing to Serper). In the app, early extraction can share
  Groq's minute with the classifier, so these times don't include that load.
- **Change needed:** none. 90% of turns are within 5 s, so the private route (`app/interview/`) was left as it is.
