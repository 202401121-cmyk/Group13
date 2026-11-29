# Sprint 5 review check

- **Checked by:** Palak Patel (QA), task #72 (S5-18), on 29 November 2026, 16:00 to 19:50 UTC.
- **Commit:** `main` at **`fd5447a`** (Merge pull request #182). CI run 46281576303 passed all 6 jobs on it, the quality
  gate among them, and the main-only browser test (Merge e2e, run 46281576323) passed too
  ([c4-ci-on-main.txt](sprint-5-check/c4-ci-on-main.txt)).
- **When:** every Sprint 5 pull request (#155 to #182) was merged. None was open
  ([c4-pull-requests.txt](sprint-5-check/c4-pull-requests.txt)).
- **Scope:**
  - every acceptance criterion of US-06, US-11, US-22, US-23, US-41, US-29, US-33, US-34, US-35 and US-51, in backlog
    order;
  - D-81's carried items: US-04 criterion 4, US-19 criterion 4, US-24 criterion 6, the INP check and private
    preferences;
  - US-49's survival, with what its gate counts;
  - the live drills and staging health;
  - the demo items;
  - CI on `main`, TruffleHog, and AI tool names in Sprint 5's commits and pull requests;
  - the usability results from by-hand job 8.
- **Nothing changed:** no application code, test, configuration, workflow, contract or migration was touched. This
  report and its evidence folder, [sprint-5-check/](sprint-5-check/), are the only new files. A failure is reported
  here, never fixed.
- **Machine:** Windows 11, Python 3.11.15 in a new virtual environment, Node 24.22.3 (the version `engines` asks
  for), Docker with `pgvector/pgvector:0.8.2-pg17` (Postgres 17.10, the image CI uses).

Each result is PASS, FAIL, BLOCKED or N/A, and names the evidence file that holds the command and its output. No check
was run again to get a pass. Where a test was run a second time on its own, it was to tell a broken test from a
load-sensitive one, and the counted run stands (decisions 4 and 5).

## 1. Summary

**Verdict: Not yet: 10 failures (8 FAIL, 2 BLOCKED).**

| Check | PASS | FAIL | BLOCKED | N/A |
|---|---|---|---|---|
| C1 Acceptance criteria (43 rows) | 39 | 3 | 1 | 0 |
| C1 D-81's carried items (5 rows) and US-49's survival (1 row) | 3 | 3 | 0 | 0 |
| C2 Live drills and staging (5 rows) | 4 | 0 | 1 | 0 |
| C3 Demo items (7 rows) | 6 | 1 | 0 | 0 |
| C4 CI, regression and scans (7 rows) | 6 | 1 | 0 | 0 |
| C5 Usability results (1 row) | 0 | 0 | 1, the same as S5-B1 | 0 |
| **Distinct failures** | | **8** | **2** | |

| ID | Failure | Owner |
|---|---|---|
| S5-F1 | US-22 criterion 3 (target): the citation check wrongly rejects 16.7% of right sentences (5 of 30), against at most 15%. It catches 100% of the wrong ones. #162 and #163 both say so | Rushiraj Navar |
| S5-F2 | US-51 criterion 1 (target): paraphrase consistency is 1 of 10 pairs, against at least 8. 8 of the 10 pairs had no scored pick, because the live searches ranked nothing (#180) | Harsh Kodavala (US-51); the ranking gap behind it: Jhanvi Barot and Vaishvi Mehta |
| S5-F3 | US-51 criterion 2 (target): personalisation is 1 of 5 different top picks, against at least 3. All five personas picked the same phone | Harsh Kodavala, with the same ranking gap |
| S5-F4 | Carried, US-04 criterion 4 (target): the product-aware stop asks 12.3% fewer questions, not 30%, at the same accuracy. Nothing shipped in `app/` (#170). Same as S4-F1 | Jenish Kavad (#170); Om Pandya (D-75) |
| S5-F5 | Carried, US-19 criterion 4 (target), as written: the close brief's median Spearman is still 0.8929, under 0.9. Counting each tie group as one position gives 1.0 (#171, P-45), which the Product Owner would have to accept as the measure | Rushiraj Navar |
| S5-F6 | Carried, US-24 criterion 6: no live buy link in this check opened the store's own page. All 3 offers in R1 were "via Google Shopping" links. #173 saw 1 of 17 | Jenish Kavad |
| S5-F7 | The mock browser suite (not in CI) had 3 failures in its counted run, on the memory and account pages. All 3 pass when run alone, so they fail under the full suite's load | Yash Patel (the two specs); Manu Pardhan (the suite's timing project) |
| S5-F8 | Demo item "enrichment raising coverage" can't be shown: the top 5's evidence coverage moved from 0.1016 to 0.1069 on 10 briefs (+0.5 points), and no product entered the ranking (33 before, 33 after). Live, this check's caps refused most of enrich's look-ups | Jhanvi Barot (US-41) |
| S5-B1 | US-33 criterion 1, the testers half, is BLOCKED: by-hand job 8 has not run. `docs/usability-test.md`'s results table is empty and #165 says "Not run yet". The reading-level half passes | Manu Pardhan (US-33), with the testers of by-hand job 8 |
| S5-B2 | Staging health is BLOCKED: this check has no copy of the staging addresses (D-65), and its search for them was refused by the session's guard. The commands to run are in [c2-staging.txt](sprint-5-check/c2-staging.txt) | Om Pandya (the addresses); Pal Jalodara (Render) |

**What Sprint 4's failures became:**
- S4-F1 (US-04): still not met (S5-F4).
- S4-F2 (US-19): still not met as written (S5-F5).
- S4-F3 (US-24): still not met live (S5-F6).
- S4-F4 (AI tool names): closed. The only bot reviews are on Pal's own pull requests, which D-82 allows.
- S4-F5 (INP): closed. The median of 5 runs is 112 ms, under 200.
- S4-B1 (private preferences): closed. The preferences table is live, with an owner-only policy.

## 2. How it was checked

- **A clean environment.** Every suite ran on `main` at `fd5447a`, from the branch `chore/sprint-5-check` (equal to
  `main` until this report).
  - The backend and ML ran in a new Python 3.11.15 venv: `pip install -e "backend[dev]" -r ml/requirements.txt`.
  - The frontend ran from `npm ci` on Node 24.22.3.
- **Criteria (C1).**
  - Each criterion is copied word for word from `backlog/stories.yaml`.
  - The whole backend suite ran once with `-rA`, the database tests included, and the per-story evidence files
    (`c1-us-*.txt`) list every case in each story's test files with its outcome.
  - Every test named in this report was checked against that run's results: all passed.
  - The evaluation commands ran offline and reproduced their committed records exactly, apart from timings and stamps
    ([c1-offline-evals.txt](sprint-5-check/c1-offline-evals.txt)). Records measured live (US-34's speed, US-41's
    coverage, US-51's searches) were judged on their committed files.
- **Database tests.** They ran on a throwaway `pgvector/pgvector:0.8.2-pg17` container with `REQUIRE_DB_TESTS=1`, on
  port 55432, because this machine's Windows PostgreSQL service holds 5432.
- **Live runs.**
  - **The backend** ran from a launcher kept outside the repository. It:
    - installs the guard `evals/live_briefs.py` uses, so every call to an LLM, Serper, Jina, Firecrawl or a Reddit
      archive is counted where it leaves the process, and refused past the run's cap;
    - keeps the check's budget in one ledger across the runs;
    - writes the app's INFO log;
    - with `--local-auth`, runs the signed-in stack (decision 1).
  - **The frontend** ran with `npm run dev` in live mode, as `scripts/dev.py` starts it.
  - **The walks** were a headless Chromium page driven by Playwright, typing and clicking as a shopper does, and
    answering High to every question.
  - **`.env` was never opened, printed or changed.** Each run's switches were set in the launcher's process only,
    where they win over `.env`, as `docs/drills.md` says.
  - **No Reddit text.** Evidence and screenshots hold no Reddit text, quote or username (D-53). The scan is in
    [c2-scan.txt](sprint-5-check/c2-scan.txt), and every screenshot was looked at.

  | Run | What it did | Where | Database | Caps (LLM, Serper, Reddit archive, Jina, Firecrawl) |
  |---|---|---|---|---|
  | L1 | User A's interview (saving preferences), then a search with YouTube's key and Gemini's key made up, and the citation check off (`NLI=off`) | API, local stack | local Postgres | 14, 5, 7, 3, 1 |
  | L2 | User A's next earbuds interview: what is remembered, and one forgotten in one click | API, local stack | local Postgres | 2, 0, 0, 0, 0 |
  | L3 | The same, with the memory model failing to load (drill 5's method) | API, local stack | local Postgres | 2, 0, 0, 0, 0 |
  | R1 | A guest's search at the app's normal settings, "Laptop for coding under ₹70,000" | browser, live mode | Supabase | 20, 7, 7, 3, 1 |
  | R1b | The same request and answers again, 5 minutes later, on R1's backend | browser | Supabase | what R1 left |
  | R3 | The same, with the database off | browser | off | 3, 0, 0, 0, 0 |

### Decisions I took

1. **The signed-in items ran on a local stack, not through Google.** Signing in with Google means entering a person's
   password, which the checker does not do. So the backend ran with:
   - a local Postgres database built with every migration, as the database tests build it;
   - two made-up users, A and B, in its `auth.users`;
   - the repository's own test signer (`tests/fakes/auth.py`) in place of Supabase's key set.

   The tokens were signed and checked only on this laptop, and nothing reached Supabase or Google. Everything above the
   token check is the real app: the API, the memory model, the database code and the search. These runs were driven
   through the API, so the "remembered" buttons are shown by the mock browser tests, not on a live page.
2. **Three switches shared one search (L1):** YouTube's key, Gemini's key and the citation check. The budget was 40
   LLM calls, and one search costs 15 to 20, so separate searches for each drill would not fit. Each effect shows on
   its own line, as the drill table says.
3. **Each run had its own caps** (the table above), so later runs kept room. The caps cost something visible:
   - L1's note says web search, Reddit and Firecrawl "had an error": 11 Serper, 7 Reddit and 5 Firecrawl calls were
     refused by this check, not by the app;
   - R1's enrich look-ups were mostly refused ("3 of 4 price look-ups failed").
4. **The backend's one failing test is not counted.** `test_rank.py::test_two_hundred_products_take_under_two_seconds`
   took 2.40 s under coverage, against its 2 s limit. It passed alone and in CI's backend job on `fd5447a`. It times
   decide on this laptop with coverage tracing on. CI is the gate for the backend, and it passed there. The browser
   suite has no CI run, so its counted local run is the only one, and its failures count (decision 5).
5. **The frontend browser suite.**
   - Its counted run (18:51 to 19:09 UTC) had 3 failures (S5-F7). Nothing else ran on the laptop meanwhile: the
     backend suite and the evaluations had ended, and the live runs began at 19:16. The suite itself runs 8 browsers
     at once.
   - Its timing project (the INP median and the 1-second re-rank) did not run, because it waits for the main
     project to pass. So the timing project ran once on its own (`--no-deps`). It had not run at all, so this was not
     a rerun.
   - The 3 failed tests then ran once alone, only to tell broken from load-sensitive. They passed, which is not
     counted as a pass.
6. **The evaluations rewrite their committed records.** Each record was compared after its run and then restored
   with `git checkout`. Only timings, memory readings and stamps had moved.
7. **The demo's "enrichment raising coverage" is judged on US-41's record,** because this check's caps refused most
   of R1's enrich look-ups (decision 3).
8. **Staging was not reached** (S5-B2). Looking for the addresses in the repository touched the frontend's environment
   files, and the session's guard refused it. The check did not look for them any other way.
9. **The automated accessibility score** (US-33 criterion 4) is Lighthouse's, from the browser's DevTools, run on the
   home page and on R1's live results page. No test in the repository asserts a score.
10. **Early research stayed on** (the app's default), as it is part of the normal settings. In R1b and R3 it tried to
    read during the interview even though the result then came from the cache. The caps refused those calls (48 and
    37 LLM calls), so the ledger counts them as refused, not used.
11. **US-11 criterion 3 (deleting the account) was not run live.** It needs Supabase's admin API and a real account.
    It is judged on the database test with a fake admin API, which #158 describes.
12. **The embeddings drill used drill 5's model-failing method:**
    - with the backend stopped, `backend/.cache/memory` was renamed aside;
    - the backend started with `HF_HUB_OFFLINE=1`;
    - afterwards the folder was put back.

    `MEMORY=off` turns memory off, but this method makes the model fail, which is what the worst-case row covers.

## 3. Results by check

### C1. Acceptance criteria

**US-06 Remember preferences across searches** ([c1-us-06.txt](sprint-5-check/c1-us-06.txt): 241 cases pass)

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 Each lasting preference, such as "sensitive to noise" or "never Brand X", is saved with an embedding | PASS | `tests/integration/test_memory_in_postgres.py::test_a_saved_weight_is_recalled_in_a_new_session` (a `vector(384)` row); `tests/unit/memory/test_text_and_lasting.py::test_a_leave_out_lasts_only_marked_always_and_a_brand_holds_for_every_category`. Live (L1): user A's finished interview saved 8 preferences, such as "Earbud Weight: high importance". What lasts is a weight, a must-have or an Always leave-out; "sensitive to noise" is kept as a criterion's weight | [c1-us-06.txt](sprint-5-check/c1-us-06.txt), [c2-live-l1-youtube-llm-nli-off.txt](sprint-5-check/c2-live-l1-youtube-llm-nli-off.txt) |
| 2 In a new session, the 5 most similar past preferences above similarity 0.7 pre-fill answers, marked "remembered" and changeable in one click | PASS | `tests/unit/memory/test_recall.py::test_at_most_five_the_best_first`; `tests/unit/api/test_memory_api.py::test_a_signed_in_shopper_starts_with_what_is_remembered`, `::test_forgetting_a_remembered_weight_in_one_click`; frontend "a remembered answer, with Change and Forget" (390 and 1440 px). Live (L2): A's next earbuds session started with 5 remembered answers, similarity 0.90, 0.83, 0.83, 0.82 and 0.76, each with status "remembered". One `forget` call removed one, leaving 4 | [c3-memory-and-embeddings-off.txt](sprint-5-check/c3-memory-and-embeddings-off.txt), [c1-frontend.txt](sprint-5-check/c1-frontend.txt) |
| 3 Preferences older than 90 days count for less | PASS | `test_recall.py::test_decay_halves_every_90_days`, `::test_an_item_200_days_old_at_cosine_09_scores_below_07_and_drops`. The score is cosine × 0.5^(age/90) (#157) | [c1-us-06.txt](sprint-5-check/c1-us-06.txt) |
| 4 Preferences never cross categories wrongly; a laptop budget does not fill a headphone budget | PASS | `tests/unit/memory/test_service.py::test_a_laptop_weight_never_fills_a_headphone_criterion`; the same on Postgres in `test_memory_in_postgres.py`; `test_text_and_lasting.py::test_a_budget_is_never_stored` | [c1-us-06.txt](sprint-5-check/c1-us-06.txt) |
| 5 Repeated questions fall by 50% for users with history (target, measured on 20 seeded sessions) | PASS | `python -m evals.memory_sim` reproduces `memory-sim.json`: repeated questions 160 without memory, 60 with, a 62.5% fall, at the same accuracy (0.6). The shoppers are simulated (seed 62), not people | [c1-offline-evals.txt](sprint-5-check/c1-offline-evals.txt) |
| 6 If embeddings fail, the interview runs without pre-filled answers | PASS | `test_service.py::test_the_model_failing_gives_an_empty_list_and_one_log_line`; `tests/unit/api/test_memory_restarts.py::test_every_failure_leaves_the_interview_unchanged`. Live drill (L3): see C2 | [c3-memory-and-embeddings-off.txt](sprint-5-check/c3-memory-and-embeddings-off.txt) |

**US-11 See and control what the app remembers** ([c1-us-11.txt](sprint-5-check/c1-us-11.txt): 39 cases pass)

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 The user can view, edit, export as JSON, and delete every stored preference | PASS | `tests/unit/api/test_memory_controls.py::test_the_shopper_sees_every_stored_preference_and_only_their_own`, `::test_an_edit_to_text_updates_the_embedding`, `::test_the_export_is_a_json_download_with_no_embedding_user_id_or_email`; frontend "change, forget and undo, download, and delete the account, all from the keyboard". Live: A listed their 8 preferences; B's view and export held none of A's. A leave-out can only be deleted, not edited (#158). The browser test of changing a priority with its number box (`memory.spec.ts:56`) failed in the counted run under load and passed alone (S5-F7) | [c1-us-11.txt](sprint-5-check/c1-us-11.txt), [c3-two-users.txt](sprint-5-check/c3-two-users.txt), [c1-frontend.txt](sprint-5-check/c1-frontend.txt) |
| 2 Deleting a preference also deletes its embedding | PASS | `tests/integration/test_memory_controls_in_postgres.py::test_deleting_one_preference_leaves_no_row_and_no_vector`; `test_memory_controls.py::test_deleting_one_preference_takes_its_row_and_its_embedding` | [c1-us-11.txt](sprint-5-check/c1-us-11.txt) |
| 3 Deleting the account removes all of that user's searches and preferences | PASS | `test_memory_controls_in_postgres.py::test_deleting_the_account_removes_all_four_tables_rows_and_only_the_users`, with a fake Supabase admin API; frontend "with the word, the account goes, the shopper is signed out, and a plain page says so". Not run live (decision 11) | [c1-us-11.txt](sprint-5-check/c1-us-11.txt), [c1-frontend.txt](sprint-5-check/c1-frontend.txt) |

**US-22 Check every explanation sentence against its evidence** ([c1-us-22.txt](sprint-5-check/c1-us-22.txt): 224
cases pass)

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 An NLI model checks each explanation sentence against the evidence quotes it cites | PASS | `tests/unit/explain/test_stage.py::test_with_the_model_kept_sentences_are_checked_one_batch_per_product`; `test_check.py::test_a_supported_sentence_passes_and_one_below_the_threshold_fails_in_one_batch`. Live (R1): "the citation check's model is ready (2.8 s)", then "prd_asus_vivobook_s16_s3607: 1 of 1 evidence sentences kept"; the card shows it ("It has up to 25 hours battery.") with its source | [c2-live-r1.txt](sprint-5-check/c2-live-r1.txt), [c2-r1-results.png](sprint-5-check/c2-r1-results.png) |
| 2 Unsupported sentences are removed or swapped for a plain template sentence | PASS | `test_stage.py::test_with_the_model_every_evidence_sentence_failing_gives_the_template`; `test_check.py::test_a_sentence_of_codes_numbers_alone_repeats_codes_own_and_fails_unread`. Since #163 a failed evidence sentence is dropped and code's sentences stay | [c1-us-22.txt](sprint-5-check/c1-us-22.txt) |
| 3 On 100 test pairs with deliberately wrong claims, it catches 80% and wrongly rejects at most 15% of correct ones (target) | **FAIL** (S5-F1) | `python -m evals.citation.run` reproduces `citation.json`. `pairs.csv` has 100 hand-written pairs, 50 right and 50 wrong: 40 tuned the threshold (0.9608), 60 are held out. On the 60: caught 30 of 30 wrong (1.0), but wrongly rejected 5 of 30 right (0.1667, 95% range 0.04 to 0.31). Not moved to meet it (#162). The second sheet (D-91's measure, 85 sentences) kept 0.8667 and caught 0.92 | `backend/evals/results/citation.json`, [c1-offline-evals.txt](sprint-5-check/c1-offline-evals.txt), [c4-pull-requests.txt](sprint-5-check/c4-pull-requests.txt) |
| 4 The check adds no more than 5 seconds | PASS | This check's run of `python -m evals.citation.run`: median 0.029 s, slowest 0.066 s a product (the committed `citation.json`: 0.044 and 0.081 s), limit 5 s. `test_stage.py::test_the_calls_leave_the_check_its_time_and_a_margin`; `test_nli.py::test_scoring_past_its_time_or_failing_makes_the_model_unavailable`. Live (R1): explain took 1,063 ms in all | [c1-offline-evals.txt](sprint-5-check/c1-offline-evals.txt), [c2-live-r1.txt](sprint-5-check/c2-live-r1.txt) |
| 5 If the model fails, only sentences that quote their evidence directly are shown | PASS | `test_stage.py::test_without_the_model_only_sentences_that_quote_their_evidence_stay_with_one_log_line`; `test_check.py::test_the_fallback_keeps_only_sentences_that_quote_6_words_in_a_row`; `test_nli_remote.py::test_the_service_down_or_refusing_gives_the_fallback_with_one_log_line`. Live drill (L1): see C2 | [c2-live-l1-youtube-llm-nli-off.txt](sprint-5-check/c2-live-l1-youtube-llm-nli-off.txt) |

**US-23 Compare products and re-rank instantly** ([c1-frontend.txt](sprint-5-check/c1-frontend.txt))

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 Up to 4 products can be compared side by side on the criteria | PASS | Frontend "compare 4 products, keyboard only" (390 and 1440 px); `rerank-view.test.tsx` "refuses a fifth pick and says the limit". Live (R1): the 2 ranked laptops side by side, each value with how sure it is. Only 2 were ranked, so 4 were not shown live | [c1-frontend.txt](sprint-5-check/c1-frontend.txt), [c3-r1-compare.png](sprint-5-check/c3-r1-compare.png) |
| 2 Moving a weight slider re-ranks in 1 second or less, in the browser, with no new server call | PASS | "50 products re-rank within 1 s on a slowed CPU, with no request": 788, 784 and 833 ms with the CPU slowed 4 times (decision 5). Live (R1): moving two sliders, typing in a number box and changing the budget made no request to the backend; the 6 requests were the page's own code files and a font, each loaded once | [c1-frontend.txt](sprint-5-check/c1-frontend.txt), [c2-live-r1.txt](sprint-5-check/c2-live-r1.txt) |
| 3 Each product shows how far it moved up or down | PASS | `rerank-view.test.tsx` "re-orders at once, says each move, …"; the timing test checks 50 move labels. Live: each card said "Same", as only one criterion was scored | [c1-frontend.txt](sprint-5-check/c1-frontend.txt), [c3-r1-reranked.png](sprint-5-check/c3-r1-reranked.png) |
| 4 Changing the budget or a hard rule re-filters instantly from the data already loaded | PASS | `rerank-view.test.tsx` "a higher budget lets a product back in, …", "a must-have switched on filters out what fails it, …"; `parity.test.ts` "covers every brief and recorded run, …". Live: the budget at ₹50,000 gave "Left out (15)" at once, with no request | [c1-frontend.txt](sprint-5-check/c1-frontend.txt), [c2-live-r1.txt](sprint-5-check/c2-live-r1.txt) |

**US-41 Look up missing facts for the top products** ([c1-us-41.txt](sprint-5-check/c1-us-41.txt): 245 cases pass)

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 After a first ranking, the top 5 products' highest-weight criteria with no evidence trigger a targeted lookup | PASS | `tests/unit/test_pipeline_facts.py::test_fact_targets_are_the_top_products_highest_weight_gaps_with_a_stand_in`, `::test_the_first_rankings_order_reaches_the_fact_look_up`; `tests/unit/enrich/test_wider_targets.py::test_nothing_ranked_fills_the_five_from_cant_tell_with_each_ones_hold_first`. `us41-enrich-coverage.json`: 1 to 5 targets in each finished run | [c1-us-41.txt](sprint-5-check/c1-us-41.txt) |
| 2 At most 6 searches and 1 batched LLM call per search, cached for 7 days | PASS | `tests/faults/test_enrich_rank_split.py::test_enrichs_searches_are_never_passed_with_failovers`; `test_fact_lookup.py::test_enrichs_cache_keeps_a_page_seven_days_and_no_longer`; `test_wider_pages.py::test_a_spec_and_a_criterion_go_in_one_call`. The record: 1 to 6 searches and 0 to 1 calls a run | [c1-us-41.txt](sprint-5-check/c1-us-41.txt) |
| 3 A value is kept only when the retrieved page actually supports it, and its source is cited | PASS | `test_fact_lookup.py::test_a_quote_not_on_the_page_is_dropped`, `::test_a_supported_fact_is_kept_and_cites_its_page`; `test_wider_pages.py::test_a_page_naming_a_longer_model_is_refused` | [c1-us-41.txt](sprint-5-check/c1-us-41.txt) |
| 4 Products are then re-scored, and only what is still missing is estimated | PASS | `test_pipeline_facts.py::test_the_top_products_missing_facts_are_found_and_only_the_rest_stays_estimated`; `test_pipeline_wider_facts.py::test_a_fact_from_another_page_raises_a_held_product_into_the_ranking`. In the live record no product was lifted into the ranking (33 before, 33 after) | [c1-us-41.txt](sprint-5-check/c1-us-41.txt), `backend/evals/results/us41-enrich-coverage.json` |
| 5 If the lookup fails, the stage is skipped and values stay estimated | PASS | `test_pipeline_wider_facts.py::test_a_look_up_that_fails_leaves_the_stage_skipped_and_the_values_as_they_were`; `test_fact_lookup.py::test_the_llm_failing_adds_nothing`. Live (R1): look-ups refused by this check's caps; enrich still ended "ok" and decide went on | [c1-us-41.txt](sprint-5-check/c1-us-41.txt), [c2-live-r1.txt](sprint-5-check/c2-live-r1.txt) |
| 6 Data coverage of the top 5 is measured before and after on 10 briefs | PASS | `us41-enrich-coverage.json` (10 briefs, 27 Nov): top-5 evidence 0.1016 before, 0.1069 after (+0.0053). The measure ran on all 10 briefs. A brief that ranked nothing has no top 5, so its before and after are empty: 3 did (e-reader, laptop, phone), and the monitor brief stopped at its clarifying question, leaving 6 with a value. The criterion asks for the measure, which exists; the size of the gain is S5-F8 | `backend/evals/results/us41-enrich-coverage.json`, [c1-us-41.txt](sprint-5-check/c1-us-41.txt) |

**US-29 Trace every claim to its evidence** ([c1-us-29.txt](sprint-5-check/c1-us-29.txt): 17 cases pass)

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 Every claim and ranking decision is stored with its source ID, quote and time | PASS | `tests/unit/api/test_saved_evidence.py::test_a_runs_citations_keep_what_each_claim_said_and_when`, `::test_every_ranking_decision_names_the_claims_behind_it_through_the_value_it_read`. A Reddit quote is stored as empty, with the reason (D-53) | [c1-us-29.txt](sprint-5-check/c1-us-29.txt) |
| 2 A saved result reopens with the same evidence | PASS | `test_saved_evidence.py::test_every_value_reopens_with_the_same_evidence_its_run_gave`. Live (L1): A's saved search reopened (200) and its battery-life evidence came back with its winning claims | [c1-us-29.txt](sprint-5-check/c1-us-29.txt), [c3-two-users.txt](sprint-5-check/c3-two-users.txt) |
| 3 An automated test picks random claims from recorded results and finds each one's source in the database | PASS | `tests/integration/test_saved_evidence_in_postgres.py::test_twenty_random_cited_claims_of_each_recorded_run_are_found_in_the_database_with_their_evidence` (seed 29, 20 claims from each of 5 recorded runs, on real Postgres) | [c1-us-29.txt](sprint-5-check/c1-us-29.txt) |

**US-33 Plain language and accessible controls** ([c1-frontend.txt](sprint-5-check/c1-frontend.txt))

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 Questions, explanations and results are at about Grade 8 reading level, and 4 of 5 non-technical testers understand a result without help | **BLOCKED** (S5-B1) | Reading level, PASS: "our own words are at about Grade 8 on every page" ("116 blocks of 8+ words; median grade 5.2; above 9: 0"). Testers: `docs/usability-test.md` has an empty results table; #165 says by-hand job 8 is "Not run yet". See C5 | [c1-frontend.txt](sprint-5-check/c1-frontend.txt), [c4-pull-requests.txt](sprint-5-check/c4-pull-requests.txt) |
| 2 The interview, sliders and compare view work with the keyboard alone | PASS | `keyboard-flows.spec.ts` (interview, sliders, compare, light and dark); "compare 4 products, keyboard only"; "change, forget and undo, … all from the keyboard". Browser tests run locally only; CI runs none (#165) | [c1-frontend.txt](sprint-5-check/c1-frontend.txt) |
| 3 Colour contrast passes WCAG AA, and every slider has a number box | PASS | `src/test/contrast.test.ts` (text 4.5:1, control edges 3:1, light and dark); the keyboard spec counts sliders without a box: 0. Live (R1): every slider had its number box | [c1-frontend.txt](sprint-5-check/c1-frontend.txt), [c3-r1-reranked.png](sprint-5-check/c3-r1-reranked.png) |
| 4 An automated accessibility check scores 90 or more | PASS | Lighthouse accessibility: home 100 (mobile), R1's live results page 100 (mobile and desktop). The axe matrix (9 tests, light and dark) passed | [c1-us-33-lighthouse.txt](sprint-5-check/c1-us-33-lighthouse.txt) |

**US-34 Fast responses and exact-match cache** ([c1-us-34.txt](sprint-5-check/c1-us-34.txt): 145 cases pass)

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 90% of interview turns finish within 5 seconds | PASS | `speed.json` (20 briefs, 27 Nov): 183 of 183 turns within 5 s, the slowest 0.203 s. A typed answer that needs a model was not timed (#178). Live: L1's 8 replies each answered within 0.11 s, and L2's interview start in 0.74 s | `backend/evals/results/speed.json`, [c2-live-l1-youtube-llm-nli-off.txt](sprint-5-check/c2-live-l1-youtube-llm-nli-off.txt), [c3-memory-and-embeddings-off.txt](sprint-5-check/c3-memory-and-embeddings-off.txt) |
| 2 A full search finishes within 120 seconds and shows live progress; none runs past 150 seconds | PASS | `speed.json`: 20 of 20 within 120 s (76 to 102 s), none past 150. `tests/faults/test_result_save_faults.py::test_a_search_cut_off_at_its_150_seconds_is_still_saved_after_them`; `tests/contract/test_search_run_stream.py::test_every_streamed_progress_event_is_a_valid_progress_event`. Live: R1's results came 14.5 s after "Start research" (early research read during the interview), and the progress screen showed each stage's state and the sources found; L1's search took 80.3 s | `backend/evals/results/speed.json`, [c1-us-34.txt](sprint-5-check/c1-us-34.txt), [c2-live-r1.txt](sprint-5-check/c2-live-r1.txt), [c2-r1-researching.png](sprint-5-check/c2-r1-researching.png) |
| 3 Repeating a search within 24 hours returns from cache in 3 seconds or less | PASS | Live (R1b): the run took 0.76 s on the server (`cached: true`), and the page showed the results 2.1 s after "Start research" (the walk checks every 2 s). `speed.json`: 17 of 17 cached repeats in 0.56 to 0.66 s; 3 first searches had degraded and were not kept. `tests/unit/test_pipeline_result_cache.py::test_a_repeat_through_the_api_answers_from_the_cache_within_3_seconds` | `backend/evals/results/speed.json`, [c3-cached-repeat.txt](sprint-5-check/c3-cached-repeat.txt), [c3-r1b-cached-results.png](sprint-5-check/c3-r1b-cached-results.png) |
| 4 A cached result is reused only when the request, category and priorities match (and, for signed-in users, their stored preferences); a result scored for different priorities is never reused | PASS | `tests/unit/cache/test_result_cache.py::test_a_changed_weight_misses`, `::test_changed_stored_preferences_miss_and_unread_ones_never_serve_or_keep`, `::test_a_different_signed_in_user_misses_and_a_guest_never_gets_a_signed_in_result`, `::test_another_category_hard_rule_or_request_misses` | [c1-us-34.txt](sprint-5-check/c1-us-34.txt) |
| 5 Measured on 20 test briefs, with the slowest stage named | PASS | `speed.json`: 20 briefs; slowest stage extract, median 68.5 s | `backend/evals/results/speed.json` |

**US-35 Modules with clear interfaces** ([c1-us-35.txt](sprint-5-check/c1-us-35.txt): 72 cases pass)

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 A brand-new category works end to end with no code change | PASS | `tests/integration/test_new_category.py::test_a_new_category_runs_end_to_end_with_no_code_change`, `::test_the_category_is_new_to_every_config_module_and_test`, `::test_added_to_categories_and_subreddits_yaml_reddit_joins_with_no_code_change`. Offline, with fakes at the outside edges; #181's live try passed every stage but ranked nothing | [c1-us-35.txt](sprint-5-check/c1-us-35.txt), [c4-pull-requests.txt](sprint-5-check/c4-pull-requests.txt) |
| 2 An LLM or search provider can be swapped by configuration only | PASS | `tests/integration/test_provider_swaps.py::test_a_route_reordered_in_models_yaml_reaches_the_new_first_provider`, `::test_a_provider_taken_off_a_route_in_models_yaml_is_never_called`, `::test_web_search_set_to_firecrawl_in_research_yaml_sends_web_queries_there`. A provider new to the code is a contract change (D-23) | [c1-us-35.txt](sprint-5-check/c1-us-35.txt) |
| 3 Each module has a documented input and output, and one integration test per module boundary | PASS | `docs/modules.md`, generated; `tests/integration/test_module_table.py::test_docs_modules_md_is_what_the_code_gives`, `::test_every_boundary_has_its_one_integration_test_and_joins_known_modules`; 21 boundary tests in `test_module_boundaries.py` | [c1-us-35.txt](sprint-5-check/c1-us-35.txt) |

**US-51 Measure consistency, personalisation and popularity bias** ([c1-us-51.txt](sprint-5-check/c1-us-51.txt): 79
cases pass)

| Story and criterion | Result | Proved by | File |
|---|---|---|---|
| 1 Paraphrase consistency - in 10 pairs of reworded queries, the top pick matches in at least 8 | **FAIL** (S5-F2) | `python -m evals.metrics_report`: "Paraphrase consistency: 1 of 10 (not met)". From the 20 paraphrase searches of 28 Nov: p02 matched, p01 picked different phones, and the other 8 pairs lacked a scored pick on at least one side (p07 and p08 had one on one side) | `backend/evals/results/metrics_report.md`, [c1-offline-evals.txt](sprint-5-check/c1-offline-evals.txt) |
| 2 Personalization strength - 5 personas on the same brief produce at least 3 different top picks | **FAIL** (S5-F3) | "Personalisation strength: 1 of 5 (not met)": all five picked OnePlus N6, decided on the one shared persona search | `backend/evals/results/metrics_report.md`, [c1-offline-evals.txt](sprint-5-check/c1-offline-evals.txt) |
| 3 Popularity bias - in scenarios where the most-mentioned product fits worst, it never ranks first | PASS | "Popularity bias: 0 of 5 (met)". `test_metrics_report.py::test_a_win_is_counted_when_the_most_mentioned_worst_fit_ranks_first`. The 5 scenarios are the made-up decide briefs; the 21 live searches (20 paraphrase and 1 persona search) gave none (#180) | `backend/evals/results/metrics_report.md`, [c1-offline-evals.txt](sprint-5-check/c1-offline-evals.txt), [c1-us-51.txt](sprint-5-check/c1-us-51.txt) |
| 4 Every metric is written to one generated results report used in the final submission | PASS | `backend/evals/results/metrics_report.md`, generated; `test_metrics_report.py::test_the_report_is_the_same_on_two_runs_from_the_same_recorded_inputs`, `::test_main_writes_both_files_and_refuses_arguments` | [c1-us-51.txt](sprint-5-check/c1-us-51.txt) |

**D-81's carried items, and US-49's survival** ([c1-carried.txt](sprint-5-check/c1-carried.txt): 325 cases pass;
[c1-us-49.txt](sprint-5-check/c1-us-49.txt): 52 cases pass)

| Item | Result | Proved by | File |
|---|---|---|---|
| US-04 criterion 4: the fixed questionnaire's accuracy with 30% fewer questions (target) | **FAIL** (S5-F4) | `python -m evals.interview_stop`: "not met (12.3% fewer questions, accuracy 0.6067 against 0.6)". `python -m evals.interview_sim --planners fixed,smart,d69`: the order shipped still asks 8.0 at 0.6, the same as the fixed one | [c1-offline-evals.txt](sprint-5-check/c1-offline-evals.txt) |
| US-19 criterion 4: rank order stable under random 10% weight changes (Spearman 0.9 or better, target) | **FAIL** (S5-F5) | `python -m evals.stability`: five briefs median 1.0; close brief median 0.8929, lowest 0.7143, "target met: False"; tie groups as one position (P-45): median 1.0 | [c1-offline-evals.txt](sprint-5-check/c1-offline-evals.txt) |
| US-24 criterion 6: links open the store's own page | **FAIL** (S5-F6) | `tests/unit/commerce/test_any_store.py::test_any_store_gets_its_own_page_once_every_check_passes` passes. Live (R1): 3 offers, all "<store> via Google Shopping" (ubuy.co.in, desertcart.com.sa, Desertcart.ae). #173 saw 1 of 17 live | [c2-live-r1.txt](sprint-5-check/c2-live-r1.txt), [c2-r1-results.png](sprint-5-check/c2-r1-results.png) |
| The INP check (S4-F5): the questions page's INP under a 4x slower CPU, 200 ms or less | PASS | `vitals.spec.ts` (median of 5 since #165): 136, 112, 104, 96 and 112 ms, median 112 ms. It is measured by the timing project, which #165 runs last on one worker so other browsers don't share the CPU; in this check's full run it did not start, so it ran on its own (decision 5) | [c1-frontend.txt](sprint-5-check/c1-frontend.txt) |
| Private preferences (S4-B1): visible only to their owner, by row-level security | PASS | `tests/integration/test_preferences_table.py::test_row_level_security_is_on`, `::test_the_one_policy_shows_a_signed_in_user_only_their_own_rows`, `::test_user_a_cannot_select_user_bs_preferences`, `::test_anon_reads_nothing`. Live project: `preferences` has RLS on and `preferences_select_own`. Live API: B could not read, edit or delete A's preferences (404) | [c1-carried.txt](sprint-5-check/c1-carried.txt), [c3-supabase.txt](sprint-5-check/c3-supabase.txt), [c3-two-users.txt](sprint-5-check/c3-two-users.txt) |
| US-49 still holds: at least 90% of expected products survive extraction | PASS | `python -m evals.gate`: survival 0.9922, claims kept 136, label disagreements 0; floor 0.9422 (`evals.thresholds --check`: 89 floors, 0 problems). **What it counts:** the 5 recorded runs `gate_*`, replayed offline. The expected products are those a person listed on the labelled pages that got their recorded extraction answer (19 of 23 pages), each once: 128. A product survives if a name extraction gave holds all its words, or all but the brand: 127 did. Laptop 55 of 56 (missed "HP OMEN X 17-inch gaming laptop"), air fryer 24 of 24, smartphone 37 of 37, smartwatch 10 of 10, earbuds 1 of 1 | `backend/evals/results/us49-gate.json`, `backend/evals/thresholds.yaml`, [c1-offline-evals.txt](sprint-5-check/c1-offline-evals.txt), [c1-us-49.txt](sprint-5-check/c1-us-49.txt) |

### C2. Live drills and staging

| Drill | Result | Detail | File |
|---|---|---|---|
| YouTube and one LLM key switched off together: the search finishes with a coverage note | PASS | L1, with YouTube's and Gemini's keys made up. YouTube's two searches got HTTP 400, and Gemini's calls errored, then "skipped: cooling"; Groq answered all 10 calls that succeeded. The search finished in 80.3 s with 5 products scored, and the note says "YouTube had an error." The same note also names web search, Reddit and Firecrawl, which this check's caps refused (decision 3) | [c2-live-l1-youtube-llm-nli-off.txt](sprint-5-check/c2-live-l1-youtube-llm-nli-off.txt) |
| The NLI model switched off: explanations keep only sentences that quote their evidence | PASS | L1, `NLI=off`. Two products had an evidence sentence written; neither quoted its evidence, and both were dropped ("0 of 1 evidence sentences kept"). Every explanation shows only code's own sentences, which cite no quote | [c2-live-l1-youtube-llm-nli-off.txt](sprint-5-check/c2-live-l1-youtube-llm-nli-off.txt) |
| Embeddings switched off: no remembered answers, the interview runs | PASS | L3: the model's folder set aside and downloads off. A's new earbuds session started with 0 remembered answers (5 in L2), and the interview went on to its third question. One warning line: "memory: nothing recalled: the download failed (LocalEntryNotFoundError)" | [c3-memory-and-embeddings-off.txt](sprint-5-check/c3-memory-and-embeddings-off.txt) |
| The database off: the search finishes and says it was not saved | PASS | R3. Health said `"database": "off"`. The search finished, and the page said "This result isn't saved. It stays at this address for up to 30 minutes, then it's gone." The log said "search not saved: the database is off". Supabase holds no row for its session. The result came from the result cache (R1's), so what ran without the database was intake, the interview and the end of the search, the save among it; a full search with the database off is Sprint 4's live R2 and `tests/worst_case/test_worst_case.py::test_the_database_down_or_asleep` | [c2-live-r3-db-off.txt](sprint-5-check/c2-live-r3-db-off.txt), [c2-r3-db-off-results.png](sprint-5-check/c2-r3-db-off-results.png), [c3-supabase.txt](sprint-5-check/c3-supabase.txt) |
| Staging health | **BLOCKED** (S5-B2) | Not reached (decision 8). The commands and the expected answers are in the file | [c2-staging.txt](sprint-5-check/c2-staging.txt) |

### C3. Demo items

| Item | Result | Detail | File |
|---|---|---|---|
| Memory pre-fill with "remembered" and a one-click change | PASS | L2, through the API: 5 answers pre-filled and marked "remembered", similarity 0.76 to 0.90; one `forget` call took one away. The buttons on the page: "a remembered answer, with Change and Forget" passed in the browser suite (decision 1) | [c3-memory-and-embeddings-off.txt](sprint-5-check/c3-memory-and-embeddings-off.txt), [c1-frontend.txt](sprint-5-check/c1-frontend.txt) |
| A planted wrong claim caught | PASS | With the real model, offline: the 22 wrong sentences Om and Rushiraj wrote by hand for the second sheet, and the 3 the app wrote, were caught 23 of 25 times. In the 60 held-out test pairs, all 30 wrong ones were caught | [c1-offline-evals.txt](sprint-5-check/c1-offline-evals.txt) |
| Sliders and compare with no network call | PASS | R1: two sliders moved, a number box typed, the budget changed and 2 products compared, with no request to the backend (6 requests, all the page's own code files and a font, loaded once) | [c2-live-r1.txt](sprint-5-check/c2-live-r1.txt), [c3-r1-reranked.png](sprint-5-check/c3-r1-reranked.png), [c3-r1-compare.png](sprint-5-check/c3-r1-compare.png) |
| Enrichment raising coverage | **FAIL** (S5-F8) | The record shows +0.5 points (0.1016 to 0.1069) and no product entering the ranking. Live, R1's look-ups were mostly refused by this check's caps (decision 7) | [c1-us-41.txt](sprint-5-check/c1-us-41.txt), [c2-live-r1.txt](sprint-5-check/c2-live-r1.txt) |
| Prices with as-of times | PASS | R1: "Price as of 12:56 am" on each offer; two above ₹70,000 marked "Above your budget"; the runner-up "No store offer" with "Search stores" and the price a source gave | [c2-r1-results.png](sprint-5-check/c2-r1-results.png) |
| A cached repeat in 3 s or less | PASS | R1b: 0.76 s on the server, `cached: true`; on the page 2.1 s after "Start research", saying "From a search made at 12:56 am" | [c3-cached-repeat.txt](sprint-5-check/c3-cached-repeat.txt), [c3-r1b-cached-results.png](sprint-5-check/c3-r1b-cached-results.png) |
| Two test users signed in; A cannot read B's searches or preferences | PASS | Local stack (decision 1). The two made-up users are alike, so one held data and the other tried to reach it: B tried A's saved search, its evidence and A's preferences. B got 404 for the search and for its evidence (once the route had both its query fields; the first tries got 422 for a missing field), and 404 to edit or delete A's preference. B's own list and export were empty. A read their own search and evidence (200) and kept all 8 preferences. (B's read of the run by id answered that finished runs are only kept a while, which says nothing about owners.) The live project's policies are owner-only on all four tables that hold a user's rows | [c3-two-users.txt](sprint-5-check/c3-two-users.txt), [c3-supabase.txt](sprint-5-check/c3-supabase.txt) |

### C4. CI, regression and scans

| Check | Result | Detail | File |
|---|---|---|---|
| CI on `main` (`fd5447a`): every job, the quality gate among them | PASS | secrets, quality-gate, frontend, backend-windows, ml and backend: all success | [c4-ci-on-main.txt](sprint-5-check/c4-ci-on-main.txt) |
| The new main-only browser test (merge-e2e, US-50) | PASS | Run 46281576323 on `fd5447a`: success; the four runs before it on `main` succeeded too | [c4-ci-on-main.txt](sprint-5-check/c4-ci-on-main.txt) |
| The whole backend suite, with the database tests | PASS | 8,665 cases: 8,664 passed, 1 failed, 0 skipped. The failure is the 2-second decide timing test, under coverage only (decision 4). Ruff, ruff format, mypy, the coverage gates and the contracts export: clean | [c4-backend-full.txt](sprint-5-check/c4-backend-full.txt) |
| Frontend install, lint, typecheck, unit tests and build | PASS | On Node 24.22.3 from `npm ci`: lint and typecheck clean, 1,163 tests in 49 files pass, the build succeeds | [c1-frontend.txt](sprint-5-check/c1-frontend.txt) |
| Frontend browser suite, mock mode (not in CI) | **FAIL** (S5-F7) | 269 passed, 3 failed, 7 skipped, 2 did not run (the timing project). The 3: `account.spec.ts:324` (timed out at 120 s), `memory.spec.ts:56` (a button not focused) and `memory.spec.ts:422` (a clock call). All three pass alone (decision 5) | [c1-frontend.txt](sprint-5-check/c1-frontend.txt) |
| TruffleHog | PASS | `main`'s full history: 0 verified, 0 unverified. Every ref in this clone: the same 4 unverified made-up Postgres URLs as in Sprint 4, on old branches never on `main` | [c4-trufflehog.txt](sprint-5-check/c4-trufflehog.txt) |
| No AI tool names in any Sprint 5 commit or pull request (D-10; D-82's exception for Pal's reviews only) | PASS | 57 commits and 28 pull requests checked. Every match is allowed: a person's co-author line (Om), Groq's model ids, and the review bot on #155, #177, #178 and #181, all opened by Pal Jalodara (D-82). No other member's pull request has one | [c4-ai-names.txt](sprint-5-check/c4-ai-names.txt) |

### C5. Usability results (by-hand job 8)

| Check | Result | Detail |
|---|---|---|
| The results copied in, with US-33's 4-of-5 criterion judged from them | **BLOCKED** (S5-B1, counted once) | There are no results to copy. `docs/usability-test.md` has the method and an empty table ("Understood: ___ of 5"), and #165 lists the job as "Not run yet". Five non-technical testers, each tested alone, are still needed |

## 4. Failures

**S5-F1. US-22 criterion 3: too many right sentences are rejected.**
- **Expected:** catch 80% of wrong claims, and wrongly reject at most 15% of right ones.
- **Found** (`python -m evals.citation.run`, offline, the real model, threshold 0.9608): on the 60 held-out pairs,
  30 of 30 wrong caught (1.0), and 5 of 30 right rejected (0.1667, 95% range 0.04 to 0.31).
- **Note:** the threshold was not moved to meet it (#162). The second sheet's measure (D-91) is met and keeps the check
  on by default, but it is not this criterion's measure.
- **Owner:** Rushiraj Navar.

**S5-F2 and S5-F3. US-51 criteria 1 and 2: the live searches rank too little to measure.**
- **Expected:** 8 of 10 paraphrase pairs with the same top pick; 3 different top picks from 5 personas.
- **Found** (`python -m evals.metrics_report`, from the 21 live searches of 28 Nov): 1 of 10, and 1 of 5.
- **Why:** 14 of the 20 searches ranked nothing, or nothing with a score (#180), so most pairs have no pick to compare,
  and the personas all reached the same one phone.
- **Owner:** Harsh Kodavala (US-51). The ranking gap behind it: Jhanvi Barot (extract) and Vaishvi Mehta (decide).

**S5-F4. Carried: US-04 criterion 4.**
- **Found** (`python -m evals.interview_stop`): the product-aware stop asks 7.02 questions against the fixed order's
  8.0 (12.3% fewer, not 30%), at accuracy 0.607 against 0.6. `may_ship: false`, so nothing changed in `app/`.
- **Owner:** Jenish Kavad (#170). Om Pandya decides whether D-75 accepts it as it stands.

**S5-F5. Carried: US-19 criterion 4, as written.**
- **Found** (`python -m evals.stability`): close brief median 0.8929, lowest 0.7143. With each tie group as one
  position (P-45), 1.0. If the Product Owner accepts the tie-aware measure, this row passes.
- **Owner:** Rushiraj Navar.

**S5-F6. Carried: US-24 criterion 6.**
- **Found:** R1's 3 offers were all Google Shopping links, from ubuy.co.in, desertcart.com.sa and Desertcart.ae.
  `test_any_store.py` proves the swap to a store's own page in code; #173's live run swapped 1 of 17.
- **Owner:** Jenish Kavad.

**S5-F7. The mock browser suite failed 3 tests under load.**
- **Where:**
  - `e2e/quality/account.spec.ts:324`: "axe, … signed in: My searches, a saved result, not found, the profile, and both
    menus". It timed out at 120 s.
  - `e2e/quality/memory.spec.ts:56`: "a priority changes with its number box, …". The "Change" button was not focused
    within 5 s.
  - `e2e/quality/memory.spec.ts:422`: "axe, … the list, a change, Undo, the dialogs and the confirmation page". It
    failed with `clock.pauseAt: Cannot fast-forward to the past`.
- **Context:** the counted run was 18:51 to 19:09 UTC, with nothing else running on the laptop (the suite runs 8
  browsers at once). All three pass alone, in 52 s together. A failing chromium project also stops the timing project, so
  the INP and re-rank budgets go unmeasured in a full run.
- **Owner:** Yash Patel (the two specs) and Manu Pardhan (the suite's timing project). The suite needs to stay
  steady under load, for example with longer limits for these specs or by running them on one worker.

**S5-F8. The demo's "enrichment raising coverage" can't be shown.**
- **Found:** `us41-enrich-coverage.json`: the top 5's evidence coverage was 0.1016 before enrich and 0.1069 after, on
  the 6 of 10 briefs that had a top 5. No product entered the ranking (33 before, 33 after). #176: prices "eat the 6
  searches".
- **Owner:** Jhanvi Barot (US-41).

**S5-B1. US-33's testers have not run** (by-hand job 8).
- **Owner:** Manu Pardhan (US-33), with whoever runs by-hand job 8. When five people have been tested, copy the table
  into `docs/usability-test.md`, and the 4-of-5 criterion can be judged.

**S5-B2. Staging health was not checked.**
- **Owner:** Om Pandya, who holds the addresses (D-65), or Pal Jalodara (Render). Run the three commands in
  [c2-staging.txt](sprint-5-check/c2-staging.txt); expect schema 1.11.0, `"database": "ok"`, and, if the citation
  service is deployed, `"model": "ready"`.

## 5. Live-call ledger

| Service | Budget | L1 | L2 | L3 | R1 | R1b | R3 | Used | Refused by this check, never sent |
|---|---|---|---|---|---|---|---|---|---|
| LLM | 40 | 14 | 1 | 1 | 19 | 1 | 3 | **39** | 87 (L1 2, R1b 48, R3 37) |
| Serper | 12 | 5 | 0 | 0 | 7 | 0 | 0 | **12** | 17 (L1 11, R1 6) |
| Reddit archive | 14 | 7 | 0 | 0 | 7 | 0 | 0 | **14** | 20 |
| Jina | 6 | 2 | 0 | 0 | 1 | 1 | 0 | **4** | 0 |
| Firecrawl | 2 | 0 | 0 | 0 | 1 | 0 | 0 | **1** | 7 |
| YouTube (no budget) | none | 2 | 0 | 0 | 7 | 0 | 0 | 9 | 0 |

The app's own counter (`backend/.cache/research/usage.json`) moved Serper from 6 to 18 for 29 Nov. Serper's day cap
is 80 (D-78). Details: [c2-live-call-ledger.txt](sprint-5-check/c2-live-call-ledger.txt).

## 6. Sessions this check created

**In the live Supabase project** (checked with counts only, [c3-supabase.txt](sprint-5-check/c3-supabase.txt)):

| Session | Run | Rows |
|---|---|---|
| `sess_54815c73784290ca1ed8f26d` | R1, database on | One in `public.requests` and one in `public.searches`, both a guest's (no owner) |
| `sess_184656232dcf0b2fd0f2da2d` | R1b, the cached repeat | One in `public.requests` and one in `public.searches`, both a guest's |
| `sess_2d8c0135afda2e266ae0f4eb` | R3, database off | None |

**On the local stack only** (a throwaway local Postgres, `s5c_local`, gone with its container; never Supabase):
`sess_6ad443892b5968a40619f259` (L1), `sess_71c91e7efff87e44dfbc91b9` (L2) and `sess_50baf16baa7e3e5fa4f15b0c`
(L3), for the made-up users A and B.

For Om, to remove R1's and R1b's rows when the review is done. The check did not run this:

```sql
delete from public.searches where session_id in ('sess_54815c73784290ca1ed8f26d', 'sess_184656232dcf0b2fd0f2da2d');
delete from public.requests where session_id in ('sess_54815c73784290ca1ed8f26d', 'sess_184656232dcf0b2fd0f2da2d');
```

## 7. Observations (not counted)

- **O1. The best match was ranked on a wrong value.**
  - **What:** R1's best match, "acer aspire go 15", shows Battery Life "2 years", marked verified, from a Reddit post.
    That reads like a warranty, not a battery life. It is the only scored criterion, so it alone puts the laptop
    first with "High confidence" and "100% chance of ranking first".
  - **Suggested owners:** Jhanvi Barot (extract), Vaishvi Mehta (verify and decide).
- **O2. The confidence and coverage look stronger than the evidence** (Sprint 4's O1, still there).
  - **What:** "High confidence", "100% chance of ranking first" and "Data coverage 100%" sit next to "Checked 1 of 9
    criteria".
  - **Suggested owners:** Rushiraj Navar (US-19), Vaishvi Mehta (US-18).
- **O3. Layout shift on the live results page, desktop.**
  - **What:** Lighthouse measured CLS 0.382 on desktop and 0.094 on mobile. The budget is 0.1 at p75 on mobile (D-45),
    and this was the dev server, not a production build.
  - **Suggested owner:** Manu Pardhan.
- **O4. The trade-off still names the product's strength** (Sprint 4's O12).
  - **What:** "Its weak point is battery life, with a score of 9 out of 10", on the card ranked first for battery
    life.
  - **Suggested owner:** Jhanvi Barot (US-20).
- **O5. Offers from stores abroad** (Sprint 4's O6).
  - **What:** a search for India showed offers from desertcart.com.sa (Saudi Arabia) and Desertcart.ae (the UAE).
  - **Suggested owner:** Jenish Kavad (US-24).
- **O6. Mistral is off for every run.**
  - **What:** "llm mistral switched off for this run: mistral: HTTP 402 (the account needs a plan or credits)". The
    provider pool is one smaller than `config/models.yaml` says.
  - **Suggested owner:** Om Pandya (the accounts).
- **O7. Early research spends calls on a search that will come from the cache.**
  - **What:** in R1b and R3 the result came from the cache, but early research had already started reading during the
    interview: 48 and 37 LLM calls, which this check refused. Without caps, these would use the providers' minute and
    day for nothing.
  - **Suggested owners:** Vaishvi Mehta (early research, #175), Pal Jalodara (the result cache, #178).
- **O8. The saved-search routes take the row's id, not the run's.**
  - **What:** `GET /api/me/searches/srch_…` answers 404 even for its owner. The routes want the id from the user's own
    list (a UUID). The page uses the list, so shoppers are not affected, but the two ids are easy to mix up.
  - **Suggested owner:** Harsh Kodavala (the account routes).
- **O9. Product names keep the source's case.**
  - **What:** the best match shows as "acer aspire go 15" in lower case, next to "ASUS Vivobook S16 (S3607)".
  - **Suggested owner:** Jhanvi Barot (match and names).
- **O10. Few products are ranked live.**
  - **What:** R1 ranked 2 laptops and left 66 under "Couldn't check", so compare could show only 2. This is the same
    gap behind S5-F2 and S5-F3.
  - **Suggested owners:** Jhanvi Barot, Vaishvi Mehta.

## 8. Coverage

This check adds only this report and its evidence. It changes no code, so the diff has no line of code to cover
(D-96, D-97), and no `pragma: no cover` was added. The project's overall coverage is unchanged, from this check's one
full run with the database, `--cov=app --cov=evals --cov-branch`, on `main` `fd5447a`:

| | Lines | Branches |
|---|---|---|
| `app` (the gates' scope) | 97.87% (20,710 of 21,161) | 95.28% (5,105 of 5,358) |
| `app` + `evals` | 95.54% (24,810 of 25,969) | 92.78% (6,027 of 6,496) |
