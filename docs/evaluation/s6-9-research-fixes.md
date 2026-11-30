# Research fixes from Sprint 5's live runs (S6-9: US-12, US-38, US-34)

Four small fixes, each found in a Sprint 5 live run.

## 1. Review queries carry no budget (US-12, US-38; found in #181)

In #181's live run, "under ₹15,000" was sent to the review sites. Three of the four review pages it brought back were
about other products under that price: geysers, phones and washing machines.

- **Review queries:** neither the review-site queries nor the one YouTube review search now carry the budget.
- **Where the budget stays:** only in the shopping and price query, "best <category> <budget>" (a web query), and in
  enrich's and commerce's own shopping searches.
- **The query count:** the budget no longer adds or drops a query. When a use narrows the main review query, the
  review sites are also asked about the category as a whole.

Queries before and after (`app/research/queries.py`), for #181's brief and the laptop brief:

| Brief | Before | After |
|---|---|---|
| Pressure washer, car and bike, under ₹15,000 (no known use) | best pressure washer under 15000 rupees India (web) | the same |
| | pressure washer review India (review) | the same |
| | pressure washer buying guide India (web) | the same |
| | pressure washer recommendations (web) | the same |
| | **pressure washer under 15000 rupees review India (review)** | **dropped** |
| | YouTube: **best pressure washer under 15000 rupees review** | YouTube: **best pressure washer review** |
| Laptop for coding under ₹70,000 | best laptop for coding under 70000 rupees India (web) | the same |
| | laptop for coding review India (review) | the same |
| | laptop buying guide India (web) | the same |
| | laptop for coding recommendations (web) | the same |
| | **laptop under 70000 rupees review India (review)** | **laptop review India (review)** |
| | laptop for coding comparison India (web, held slot) | the same |
| | YouTube: **best laptop for coding under 70000 rupees review** | YouTube: **best laptop for coding review** |

## 2. A category's Reddit settings live in one file (US-12, US-13; found in #181)

In #181, a new category needed two files for Reddit: `categories.yaml` and `reddit_subreddits.yaml`. The subreddit
loader refused any category that `categories.yaml` didn't name.

- **The one file:** `backend/config/reddit_categories.yaml` now holds each category's Reddit settings:
  - its subreddits, from `reddit_subreddits.yaml`, which is removed;
  - how much a thread in each subreddit counts, from `reddit_quality.yaml`'s per-category rows, which are removed.
- **What `reddit_quality.yaml` keeps:** only the weights for every other thread (`listed`, `unknown`).
- **A new category** needs only its entry in this file, with a `family` for the shared subreddits.
- **A category `categories.yaml` names** still needs an entry here, and takes its family from there.
- **The test:** every listed category finds the same subreddits, in the same order, with the same weights, as on main
  (`backend/tests/fixtures/research/reddit_before_migration.json`).
- **Unchanged (D-53):**
  - Reddit is read only through the archives or Reddit's own API, never scraped and never through keyless endpoints;
  - usernames are kept only as a salted hash;
  - Reddit data is cached for at most 24 hours.

  The file takes only its own keys, so it can't name an address.

## 3. One wake call to the citation service per search (US-22, US-34; found in #182)

With early research on, a search's stages are built twice: once by the early job during the interview, and again by
the confirmed search. Each build sent a GET `/health` to wake the service.

- **Now:** the wake is skipped while one is on its way, or when the service answered one less than 10 minutes ago.
- **Why 10 minutes:** the host sleeps after 15 minutes with no request, and a search takes 150 s at most.
- **A wake that failed doesn't count,** and nor does one the host answered with anything but 2xx (a 502 or 503
  while it starts): the next search tries again.
- **The test:** an early job and its confirmed search, built from the real default stages, send one GET `/health`. On
  main they send two.

## 4. The early-search test passes when run alone (US-34; found in #182)

`test_a_job_that_left_no_report_with_the_window_still_open_is_read_by_the_search_itself` failed when run alone under
coverage (92.0 against 91.48 ± 0.5).

- **The cause:** it measured the wait from the end of the whole search, so the stages after extraction counted too.
- **The shared state:** in a fresh process those stages read their config files and import their modules for the first
  time. Examples are the fallback criteria sets, the category label and the lexicon, each read once and kept for the
  process. In its file, earlier tests had already done that. Alone, it took 0.55 s, over the 0.5 s tolerance.
- **The fix:** the test now keeps the moment the wait was asked for and checks against that (tolerance 0.05 s), so it
  no longer depends on what ran before it. It also checks the window is the search's own: its 150 s, less one read's
  limit and every later stage's.
- **Checked:** each of the file's 55 tests passed alone in its own process under coverage.

## Live check (30 Nov 2026)

The real research stage ran #181's pressure-washer brief and the laptop brief twice each, with main's queries and then
with this branch's.

- **What ran:** only the review-site searches were sent; Reddit and YouTube were off. So the review pages are the ones
  research itself picks and reads.
- **What it used:**
  - Serper 3 of 10, Firecrawl 0 of 40, LLM 0 of 40;
  - a search cached within the last 24 hours cost nothing.
- **A page is on topic** when its title or address names the category.

| Brief | Review pages on topic, before | After |
|---|---|---|
| Pressure washer | 1 of 5 | 1 of 3 |
| Laptop for coding | 5 of 5 | 7 of 7 |

- **Pressure washer:** the geyser and washing-machine pages came from the budget query, and are gone. Two rtings.com
  vacuum pages remain: they come from "pressure washer review India" itself, as no listed review site reviews pressure
  washers.
- **Laptop:** before, two of the five were budget price lists (91mobiles, Smartprix). After, those come only through
  the web query, which keeps the budget. In their place are three general laptop review pages.
