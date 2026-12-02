# Sprint 6 release check

- **Checked by:** Palak Patel (QA), task #89 (S6-15), US-50, on 3 December 2026 (India time).
- **Commit:** `main` at **`2f5552f`** (Merge pull request #213), with this check's own branch on top.
- **Scope:** the four final journeys (part 1); CI on `main`; staging within today's caps (one guest search, the demo
  script timed, one signed-in search and one drill); every member's merged pull requests; every story's status.
- **Nothing hidden:** a failure is reported here, never fixed by this check.

## 1. Summary

**Verdict: Not yet.** The code, its tests and every CI job on `main` are green, and every member has merged pull
requests. The demo does
not yet work on staging: the AI providers there were failing during this check, so the search ranked nothing.

| Check | Result |
|---|---|
| Four final journeys on the fake stack, axe on every page (part 1) | PASS: 6 of 6 tests, twice in a row on the final code; 34 axe rows, 0 violations ([run 1](sprint-6-check/e2e-merge-run-1.txt), [run 2](sprint-6-check/e2e-merge-run-2.txt)). Sign-in in these journeys is a stored test session, not Google's own pages |
| CI on `main` at its gates | PASS: all 6 CI jobs and Merge e2e ([c2-ci-on-main.txt](sprint-6-check/c2-ci-on-main.txt)) |
| Staging health | PASS: frontend 200; backend `status ok`, schema 1.15.0, database `ok` ([c3-staging-health.txt](sprint-6-check/c3-staging-health.txt)) |
| Staging guest search, the demo script timed | FAIL: steps 1-2 and 4-9 took 1 min 54 s, but nothing was ranked (section 3). The full script was not timed |
| Staging signed-in search | BLOCKED: the AI providers were failing (section 3) |
| Drill: one key off | BLOCKED: providers already failing, so one key off shows nothing new (section 3) |
| Every member has merged pull requests | PASS: all 10 (section 4; [c4-merged-pull-requests.txt](sprint-6-check/c4-merged-pull-requests.txt), [c4-commit-authors.txt](sprint-6-check/c4-commit-authors.txt)) |
| Story status | 38 met, 12 partly met, 0 not met, 1 cancelled (US-54) (section 5) |

| ID | Failure | Owner |
|---|---|---|
| S6-F1 | On staging the AI providers did not answer: intake fell back to the backup reader ("coding" was missed), a question asked back was not answered, and "3 sources could not be read, because the AI services were busy". No product was priced or ranked ("No option matched your brief"; 13 couldn't be checked). Gemini's free daily cap (20 a day, resets 08:00 UTC) explains part of it; the other providers' keys and limits on Render need checking | Pal Jalodara (Render), Om Pandya (keys) |
| S6-B1 | The signed-in staging search and the one-key-off drill are blocked by S6-F1. Run them, and the timed demo, again once a test search ranks products | Palak Patel, with Om Pandya |

## 2. CI on `main`

- **CI**, run [46976983556](https://github.com/202401121-cmyk/Group13/actions/runs/46976983556) on `2f5552f`: all six
  jobs passed: quality-gate, secrets, backend (Linux, with the 100% coverage gate and every worst-case fault test),
  backend-windows, frontend and ml ([c2-ci-on-main.txt](sprint-6-check/c2-ci-on-main.txt)).
- **Merge e2e**, run [46976983530](https://github.com/202401121-cmyk/Group13/actions/runs/46976983530) on `2f5552f`:
  passed.
- **Gates (S6-5, #213):** backend and ml at 100% of lines and branches, frontend at 100% of lines, statements and
  branches, timing tests in their own step, and every coverage exclusion with its reason
  (`docs/testing/coverage-exclusions.md`).

## 3. Staging

- **Addresses:** frontend https://shopsense-iota.vercel.app, backend `shopsense-backend-staging` on Render.
- **Health:** `{"status":"ok","schema_version":"1.15.0","database":"ok"}`.
- **Guest search, timed against the demo script** (`best laptop for coding under ₹70,000`, 2 Dec 21:47 UTC;
  [c3-staging-guest-search.txt](sprint-6-check/c3-staging-guest-search.txt)):

| Demo step | Time | What the shopper saw | Result |
|---|---|---|---|
| 1. The request understood | 10 s | Laptop, up to ₹70,000, India, with "Our backup reader filled this in. Please check it." The use ("coding") was missed | FAIL |
| 2. Criteria and interview; a question asked back | 31 s to 1 min 33 s | 9 criteria and their questions. The question asked back got "I couldn't read that, so I used the usual weight" | FAIL |
| 4. Live research progress | 1 min 44 s | The step cards ran to the end | PASS |
| 5 to 9. Ranked results, coverage, ties, claims, disputed values, the filtered list, sliders, compare, prices | 1 min 54 s | "No option matched your brief this time." 13 products under "Couldn't check", none priced. "Removing your ₹70,000 budget would let 13 products through." "3 sources could not be read, because the AI services were busy or their answers could not be used." | FAIL |
| 3, 10, 11. Memory, the worst case live, a new category | | Not run: blocked by the failures above | BLOCKED |

- **Timed part:** steps 1-2 and 4-9 took 1 minute 54 seconds, from typing the request to the results page. The full
  script (with steps 3, 10 and 11) was not timed, so "under 10 minutes" is not shown yet.
- **Signed-in search and the drill:** not run, as in S6-B1. Turning one key off while the providers already fail would
  show nothing new, and the signed-in search would meet the same failures.
- **Test sessions** this release check and the S6-26 walk-through left in Supabase, listed by exact id first, then
  deleted by those ids with Om Pandya's approval (3 Dec 2026): 3 requests and 2 searches, 0 left afterwards:

| Session | Rows |
|---|---|
| `sess_4a24ca4c61f07d1c11e0563f` | 1 request, 1 search (this check's staging guest search) |
| `sess_29b145a22402c9ede7008bf4` | 1 request, 1 search (S6-26 signed-in walk-through) |
| `sess_333219347f58a2b23ba40ec2` | 1 request (S6-26 guest walk-through) |

## 4. Merged pull requests by member

### How they were counted

- **The pull requests.** `gh pr list --repo 202401121-cmyk/Group13 --state merged` lists 211 merged pull requests,
  #1 to #213 (#27 and #116 were never merged). Each one has its own "Merge pull request #N" commit on `main`. None was
  squashed.
- **Who wrote each one.** For each merge commit, the commits it brought in were listed (`git log --no-merges P1..P2`,
  where P1 and P2 are the merge's two parents). A pull request counts for every member who wrote at least one of those
  commits.
- **Two pull requests have two authors,** so the member totals add up to 213, not 211:
  - #24: Yash Patel wrote 6 commits and Manu Pardhan 1.
  - #28: Pal Jalodara wrote 6 commits. Jenish Kavad wrote 5; his set-up commits were stacked under Pal's branch and
    came in with it.
- **One person, one name.** Git shows some members under more than one name. I joined them:
  - `paljalodara` and `Pal Jalodara` are Pal Jalodara;
  - `JenishKavad` and `Jenish Kavad` (two email addresses) are Jenish Kavad;
  - `Om-5640` and `Om Pandya` are Om Pandya.
- **Spellings.** The names below are the git author names. The team's story register writes "Yashkumar Patel" and
  "Harshkumar Kodavala"; git writes "Yash Patel" and "Harsh Kodavala".
- **Co-authors are not counted.** `Co-authored-by` lines are listed on their own, below the tables.
- **Sprint 6** is #184 to #213: 30 pull requests, merged from 29 Nov 22:26 UTC to 2 Dec 21:41 UTC (30 Nov to 3 Dec,
  India time).
- **"Opened from own account"** counts the pull requests that GitHub shows as opened by the member's own account. Om's
  account opened 95 pull requests for other members, up to #115. From #117 on, every merged pull request was opened by
  the person who wrote its commits. In Sprint 6 that holds for all 30.

### Sprint 6 (#184 to #213)

| Member | Merged PRs | PR numbers |
|---|---|---|
| Om Pandya | 1 | #184 |
| Yash Patel | 5 | #185, #201, #207, #210, #211 |
| Manu Pardhan | 1 | #194 |
| Jenish Kavad | 5 | #186, #187, #188, #190, #203 |
| Jhanvi Barot | 3 | #191, #198, #204 |
| Vaishvi Mehta | 4 | #189, #196, #205, #209 |
| Rushiraj Navar | 3 | #197, #208, #212 |
| Harsh Kodavala | 4 | #192, #195, #199, #206 |
| Palak Patel | 2 | #202, #213 |
| Pal Jalodara | 2 | #193, #200 |
| **Total** | **30** | |

### The whole project (#1 to #213)

| Member | Merged PRs | Of these, Sprint 6 | Opened from own account | PR numbers |
|---|---|---|---|---|
| Om Pandya | 23 | 1 | 23 | #2, #9, #10, #13, #18, #26, #31, #48, #49, #50, #58, #72, #73, #82, #84, #88, #89, #90, #105, #118, #129, #157, #184 |
| Yash Patel | 17 | 5 | 11 | #24, #43, #69, #80, #95, #107, #121, #152, #153, #159, #160, #164, #185, #201, #207, #210, #211 |
| Manu Pardhan | 15 | 1 | 7 | #24, #32, #44, #45, #67, #76, #97, #102, #133, #134, #137, #138, #165, #166, #194 |
| Jenish Kavad | 29 | 5 | 14 | #8, #11, #20, #23, #28, #39, #57, #60, #61, #66, #94, #99, #100, #101, #103, #120, #123, #130, #136, #144, #146, #168, #170, #173, #186, #187, #188, #190, #203 |
| Jhanvi Barot | 28 | 3 | 11 | #4, #5, #6, #19, #33, #40, #52, #53, #63, #65, #75, #78, #91, #98, #109, #112, #115, #127, #128, #135, #143, #149, #167, #174, #176, #191, #198, #204 |
| Vaishvi Mehta | 25 | 4 | 12 | #17, #21, #22, #36, #41, #64, #68, #70, #83, #86, #96, #110, #111, #122, #124, #141, #156, #158, #161, #172, #175, #189, #196, #205, #209 |
| Rushiraj Navar | 18 | 3 | 11 | #14, #15, #46, #59, #85, #87, #104, #117, #125, #147, #162, #163, #171, #179, #182, #197, #208, #212 |
| Harsh Kodavala | 15 | 4 | 9 | #25, #29, #47, #54, #92, #108, #131, #139, #148, #151, #180, #192, #195, #199, #206 |
| Palak Patel | 18 | 2 | 6 | #3, #12, #16, #30, #34, #37, #38, #71, #74, #77, #79, #113, #126, #154, #169, #183, #202, #213 |
| Pal Jalodara | 25 | 2 | 12 | #1, #7, #28, #35, #42, #51, #55, #56, #62, #81, #93, #106, #114, #119, #132, #140, #142, #145, #150, #155, #177, #178, #181, #193, #200 |
| **Total** | **213** (211 PRs) | **30** | **116** | |

### Co-authors (`Co-authored-by` lines, not counted above)

| PR | Commit author | Co-authors named |
|---|---|---|
| #1 | Pal Jalodara | Jenish Kavad, Vaishvi Mehta (one more line names no team member and is left out) |
| #24 | Yash Patel, Manu Pardhan | Manu Pardhan and Yash Patel, each on the other's commits |
| #179 | Rushiraj Navar | Om Pandya |
| #208 (Sprint 6) | Rushiraj Navar | Om Pandya |
| #212 (Sprint 6) | Rushiraj Navar | Om Pandya |

## 5. Story status

### How status was judged

- **The stories** are the 51 in `backlog/stories.yaml`, in its order. That file has no owner field. The owners come
  from the team's story register (3 Nov), written with the git spellings above.
- **The evidence** is the latest of these:
  - the per-criterion rows of the Sprint 1 verification and the Sprint 2 to 5 review checks;
  - a later pull request whose description shows the criterion met.
- **A failure counts as fixed** only when a later check passed it, or a later pull request's description shows the
  criterion met.
- **Status words:**
  - **met:** every criterion passed;
  - **partly met (N of M):** N of the story's M criteria are met;
  - **not met:** none are met;
  - **met (on its pull request only, not re-checked):** the pull request shows every criterion met, and no check has
    run them yet.
- **Sprint 6 stories:** this check's journeys ran parts of US-36 (the label, journey a), US-37 (CSV and share link,
  journey b) and US-53 (`reconnect.spec.ts`). US-42 and US-47 rest on their pull requests alone.

### Status table

| ID | Story | Owner | Status | Evidence |
|---|---|---|---|---|
| US-01 | Describe the need in plain words | Yash Patel | met | Sprint 1 verification: 6 of 7 PASS. Criterion 3 (blank text gave an HTTP 500) was fixed by #39 and passed in the 7 Nov re-check (team status notes) |
| US-02 | Detect category, use, budget and rules | Jhanvi Barot | met | Sprint 1 verification: 4 of 5 PASS. Criterion 4 (an edit left category and label disagreeing) was fixed by #40 and passed on 7 Nov |
| US-03 | Generate category-specific criteria | Jhanvi Barot | met | Sprint 1 verification: 6 of 6 PASS, after #33's fix passed the re-check |
| US-04 | Smart interview that asks only what matters | Om Pandya | partly met (4 of 5) | Sprint 5 check, S5-F4: criterion 4 asks 30% fewer questions at the same accuracy. The product-aware stop asks 12.3% fewer (7.02 against 8.0), so nothing shipped (#170). The order in use asks 8.0, the same as the fixed one (S4-F1) |
| US-05 | One question at a time | Jenish Kavad | met | Sprint 1 verification: 5 of 5 PASS (slowest turn 16 ms) |
| US-06 | Remember preferences across searches | Om Pandya | met | Sprint 5 check: 6 of 6 PASS. Repeated questions fell 62.5% (target 50%) on 20 simulated sessions |
| US-07 | Explain unfamiliar terms on request | Manu Pardhan | partly met (3 of 4) | Sprint 3 failed criteria 1 and 2 (S3-F1, S3-F4). #137 and #138 fixed them, and no check ran them again. In #137's live run, every technical question had the link (criterion 1). But 2 of 9 laptop explanations stayed above grade 9 (Storage Speed 10.0, Laptop Weight 9.2), so criterion 2 is not fully shown |
| US-08 | Understand rough answers | Pal Jalodara | met | Sprint 2 check: 3 of 3 PASS |
| US-09 | Keep must-haves separate | Pal Jalodara | met | Sprint 3 check: 5 of 5 PASS |
| US-10 | Rule out brands and features | Jenish Kavad | met | Sprint 3 check: criteria 1 and 2 PASS. Criterion 3 ("Always" saved to memory) was waiting on login. It passed in the Sprint 5 check (US-06 row 1: an "Always" leave-out lasts), after #150 and #157 |
| US-11 | See and control what the app remembers | Vaishvi Mehta | met | Sprint 5 check: 3 of 3 PASS |
| US-39 | Understand questions, skips and off-topic replies | Jhanvi Barot | met | Sprint 4 check: 11 of 11 PASS. 63 of 70 sample replies right (90%), exactly at the line |
| US-12 | Research several sources in parallel | Jenish Kavad | met | Sprint 2 check: 6 of 6 PASS |
| US-13 | Score Reddit quality and count recommenders | Vaishvi Mehta | met | Sprint 2 check: 6 of 6 PASS |
| US-38 | Add YouTube and hard-to-read pages | Pal Jalodara | met | Sprint 3 check (criterion 3, and the page parts of 4 and 5) and Sprint 4 check (1, 2, 4, 5): all PASS. #177 and #193 came later |
| US-42 | Read community posts like a person would | Harsh Kodavala | met (on its pull request only, not re-checked) | #206 (no review check yet). It covers negation, sarcasm markers, backed complaints, community labels and the 2-community, 3-mention rule. It was tested on 40 sentences and 10 products: 9 of 10 products labelled right. Sarcasm accuracy stayed at 0.50, no better than before |
| US-36 | Promotional and duplicate comments | Om Pandya (with Rushiraj Navar) | met (criterion 1 as changed by D-110) | #208: the model's F1 is 0.960 against the US-13 rules' 0.764, on 818 held-out comments (criterion 2). Criterion 1 changed: it was trained on public, people-labelled comments instead of 300 hand-labelled ones, and no source gives author age (D-110). #212: flagged comments count less and show "May be promotional" with the reason; none is deleted (criterion 3) |
| US-14 | Extract claims with exact quotes | Jhanvi Barot | met | Sprint 2 check: 6 of 6 PASS. #191 (units must fit) and #204 (battery capacity) came later |
| US-15 | Match product names and variants | Om Pandya | partly met (4 of 6) | Sprint 3 check: criteria 2 and 5 "not met yet". The matcher's default is still fuzzy (`backend/config/matcher.yaml` on `main`). Its precision of 1.0 rests on one pair, and its F1 of 0.25 is below fuzzy's 0.4. The target is precision 0.95 or better while beating fuzzy. No later pull request |
| US-16 | Learned source trust, disputes and unknowns | Rushiraj Navar | partly met (7 of 8) | Sprint 3 check: criterion 8 not met. 5 of the 30 seeded conflicts are entered. On those 5, learned trust got 3 right and majority vote 0 (`ml/results/trust_learned.json`). Unchanged since 11 Nov |
| US-40 | Never recommend an unsourced product | Jhanvi Barot | met | Sprint 3 check: 3 of 3 PASS |
| US-17 | Filter out products that break the rules | Vaishvi Mehta | met | Sprint 3 check: 5 of 5 PASS |
| US-18 | Rank on the user's priorities | Vaishvi Mehta | met | Sprint 3 check: 6 of 6 PASS |
| US-19 | Honest confidence and ties | Rushiraj Navar | partly met (4 of 5) | Sprint 5 check, S5-F5: on the close brief, the median Spearman is 0.8929, against 0.9 or better. Counting each tie group as one position gives 1.0 (P-45, #171). That passes only if the Product Owner accepts it as the measure |
| US-20 | Explain why a product fits | Jhanvi Barot | met | Sprint 4 check: 5 of 5 PASS |
| US-21 | Click any claim to see its source | Yash Patel | met | Sprint 3 check: 4 of 4 PASS |
| US-22 | Check every sentence against its evidence | Rushiraj Navar | partly met (4 of 5) | Sprint 5 check, S5-F1: it wrongly rejects 16.7% of right sentences (5 of 30), against at most 15%. It catches 100% of wrong ones. #182's second sheet (85 rows) kept 86.7% and caught 92%, but that is not this criterion's measure |
| US-23 | Compare products and re-rank instantly | Yash Patel | met | Sprint 5 check: 4 of 4 PASS (re-rank in 788 to 833 ms on a 4x slower CPU, limit 1 s). #185 adds the unchecked tier |
| US-41 | Look up missing facts for top products | Jhanvi Barot | met | Sprint 5 check: 6 of 6 PASS. Coverage of the top 5 rose only from 0.1016 to 0.1069, but criterion 6 asks only that it be measured. The demo item for it failed (S5-F8) |
| US-37 | Save or share results | Yash Patel | met | #207: PDF through print, CSV download, and a read-only share link that opens signed out. This check's journey (b) ran the CSV and the share link opened signed out, then revoked; the PDF was not tested. #207 lists a live staging check as still to do |
| US-24 | Current price and buy link | Jenish Kavad | partly met (5 of 6) | Sprint 5 check, S5-F6: criterion 6 not met. No live buy link opened the store's own page (3 of 3 were Google Shopping links). #173 swapped 1 of 17. After #186 its live run showed 0 own-page links and 3 Google Shopping links |
| US-25 | Repository, CI and secret scanning | Palak Patel | partly met (3 of 5) | Sprint 1 verification: criteria 2, 3 and 4 PASS. Criterion 1 (reworded by D-19) asks for a named reviewer on each pull request. GitHub shows a requested reviewer or a review on only 15 of 211 merged pull requests (2 of Sprint 6's 30). Criterion 5 (Slack and the Projects board) was BLOCKED in Sprint 1 and never confirmed: **unclear** |
| US-26 | One LLM wrapper with fallback | Jhanvi Barot | met | Sprint 1 verification: 11 of 11 PASS |
| US-27 | Fetch sources in parallel | Jenish Kavad | met | Sprint 2 check: 3 of 3 PASS |
| US-28 | Treat retrieved content as untrusted | Pal Jalodara | met | Sprint 2 check: 4 of 4 PASS. The 10 hostile pages passed after the check (B-4) |
| US-29 | Trace every claim to its evidence | Jenish Kavad | met | Sprint 5 check: 3 of 3 PASS |
| US-30 | Login and private preferences | Harsh Kodavala | met | Sprint 4 check: criteria 1, 3 and 4 PASS, and the past-searches half of 2. The preferences half (S4-B1) passed in the Sprint 5 check. #190 fixed a sign-in fault later |
| US-31 | Handle outside failures gracefully | Pal Jalodara | met | Sprint 4 check: 5 of 5 PASS. #184 adds the unchecked tier |
| US-32 | Core logic testable offline | Harsh Kodavala | partly met (2 of 4) | Criterion 1 passed in the Sprint 3 check and criterion 2 in the Sprint 2 check. Criterion 3: coverage passes (gates at 100% since #213), but the fast suite took 199.9 s on Python 3.11 at its last measure (Sprint 3 check), against under 60 s; I found no later time. Criterion 4: `main` is unprotected, so CI can't block a merge (Sprint 2, F-2; the Product Owner accepted it as it stands on 10 Nov) |
| US-33 | Plain language and accessible controls | Manu Pardhan | partly met (3 of 4) | Sprint 5 check: criteria 2, 3 and 4 PASS. Criterion 1 is BLOCKED (S5-B1). The reading level passes, but the 5-tester table in `docs/usability-test.md` is still empty on `main`. The redesign (#210) and favicon (#211) don't change that |
| US-34 | Fast responses and exact-match cache | Pal Jalodara | met | Sprint 5 check: 5 of 5 PASS. All 20 searches took 76 to 102 s; cached repeats took 0.56 to 0.66 s. #188: 56 of 56 typed turns within 5 s |
| US-35 | Modules with clear interfaces | Pal Jalodara | met | Sprint 5 check: 3 of 3 PASS |
| US-46 | Circuit breaker and provider rotation | Jhanvi Barot | met | Sprint 2 re-check: F-3 and F-4 PASS, so 4 of 4. The Sprint 3 additions passed too |
| US-48 | Golden tests for broken LLM output | Palak Patel | partly met (3 of 4) | Sprint 2 check: criteria 2 and 3 PASS. Criterion 1 was BLOCKED (4 parsers didn't exist). `main` now has case folders for intake, criteria, interview, extraction, enrichment and explanation, with 16 or more cases each (my count; the rubric is built in code from no model output). No check ran it again. Criterion 4 failed: a red pull request can still merge (F-2; accepted on 10 Nov) |
| US-49 | Recorded-run replay and the CI quality gate | Harsh Kodavala | met | Sprint 4 check: 5 of 5 PASS (survival 0.9922; gate 29 s). It still held in the Sprint 5 check |
| US-50 | Worst-case test suite | Palak Patel | met | #169: one test per worst-case row (15 rows), a browser test on every merge to `main`, and a drill script. Criterion 4: every fault test passed on `main` at `2f5552f` (CI run 46976983556, backend job), and the merge browser suite, with this check's four journeys, passed twice in a row |
| US-51 | Consistency, personalisation and popularity bias | Harsh Kodavala | partly met (2 of 4) | #199, the final record (1 Dec): paraphrase consistency 1 of 10 pairs (target 8), personalisation 0 different top picks of 5 (target 3), because the searches scored too few products. Popularity bias and the one report: met |
| US-52 | Walking skeleton, pipeline runner and CLI | Pal Jalodara | met | Sprint 1 verification: 5 of 6 PASS. Criterion 5 (save at the end) was fixed by #41 and #42. The Sprint 2 check's Supabase rows show a request and a search saved for each session |
| US-47 | Per-user rate limits | Vaishvi Mehta | met (on its pull request only, not re-checked) | #205, with #209 (no review check yet): 10 searches a minute per user or guest address, 200 requests a minute in all, and a 429 with a countdown until the user can try again |
| US-53 | Progress survives a dropped connection | Jenish Kavad | met | #203, and the merge suite's `reconnect.spec.ts` passed in both runs of this check: the stream reopens after waits of 1, 2, 4, 8 and 15 s and resumes from its last event. After 60 s with no update, the page says so and offers "Reload the result" |
| US-54 | Team diagnostics page | Jhanvi Barot | cancelled | Not built; no pull request. `backlog/stories.yaml` still lists it, with no cancel note, and I found no written decision |

**Counts:** 38 met (2 of them on their pull request only), 12 partly met, 0 not met, 1 cancelled (US-54), 0 unclear. One criterion
is unclear: US-25 criterion 5.

### Not completed

- **US-04** (Om Pandya, with Jenish Kavad): the shorter interview asks 12.3% fewer questions, not 30%.
- **US-07** (Manu Pardhan): 2 of 9 laptop explanations stayed above grade 9 in #137's live run, and no check ran it
  again.
- **US-15** (Om Pandya, with Rushiraj Navar): the trained matcher is off by default, and its precision target is not
  shown (one called pair).
- **US-16** (Rushiraj Navar): only 5 of the 30 seeded conflicts are entered.
- **US-19** (Rushiraj Navar): rank stability is 0.8929 against 0.9, unless the tie-aware 1.0 is accepted as the
  measure.
- **US-22** (Rushiraj Navar): it wrongly rejects 16.7% of right sentences, against at most 15%.
- **US-24** (Jenish Kavad): live buy links still go through Google Shopping, not the store's own page.
- **US-25** (Palak Patel): most pull requests have no named reviewer on GitHub, and Slack and the board are not
  confirmed.
- **US-32** (Harsh Kodavala): the fast suite is far over 60 s, and `main` can't block a red merge.
- **US-33** (Manu Pardhan): the 5-person usability test has not been run.
- **US-48** (Palak Patel): a red pull request can still merge, and the new parsers' cases were never checked again.
- **US-51** (Harsh Kodavala): paraphrase 1 of 10 and personalisation 0 of 5, against 8 and 3.
- **US-54** (Jhanvi Barot): cancelled.

### Uncertain points, for the final report

1. **Sprint 6 stories:** US-42 and US-47 are "met" on their pull requests alone, and US-37's PDF was not tested here.
   A later check should run those criteria.
2. **US-36, criterion 1:** D-110 replaced "300 hand-labelled comments" with public, people-labelled data, and no source
   gives author age. `backlog/stories.yaml` still has the old words.
3. **US-01, US-02 and US-52:** their Sprint 1 failures are shown fixed by the 7 Nov team status notes and by the Sprint
   2 check's saved rows. No report re-ran those exact rows.
4. **US-10, criterion 3:** judged from the Sprint 5 check's US-06 row, not from a US-10 row.
5. **US-48, criterion 1:** judged from my count of case files on `main`, not from a check.
6. **US-25, criterion 1:** GitHub keeps a review or a pending review request. A request removed before merge would not
   show, so the 15 of 211 may be low.
7. **US-19:** whether the Product Owner accepted the tie-aware measure (P-45) as the criterion's measure is not
   written in the Sprint 5 check.
8. **US-54:** no written decision to cancel it was found in the repository or the team notes.
9. **Owners** come from the 3 Nov story register. Later changes, if any, are not shown there.
