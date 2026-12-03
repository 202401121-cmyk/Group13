# API setup

Every outside service ShopSense calls: what it is for, how to get a key, the free limits, what its terms allow,
and what happens when it fails. Owner: Jenish Kavad. Terms and limits last checked on 3 November 2026.

Free tiers and terms change without notice. Before building on a service, run the smoke test below and re-read
its terms, then update this page.

## Rules for keys

- Keys go only in your own root `.env` (copy `.env.example`; there is no `backend/.env`). Never in code, issues,
  chat or screenshots.
- Each member makes their own keys for local work, so one person's use doesn't use up everyone's quota. The keys
  on the demo laptop are in Om's root `.env`.
- Take the least access a service offers: a read-only (or fine-grained read) Hugging Face token, and a YouTube key
  restricted to the YouTube Data API v3.
- CI never uses real keys: tests run on recorded responses and fakes, and live tests run only with
  `RUN_LIVE_TESTS=1`.

## Services

| Service | What ShopSense uses it for | Env var(s) | Terms verdict (3 Nov 2026) | Smoke test (3 Nov 2026) |
|---|---|---|---|---|
| xAI (Grok) | The paid LLM tried first for every kind of text | `XAI_API_KEY` | OK: paid (the Product Owner's choice, 3 Dec 2026) | ok (3 Dec 2026) |
| [Groq](#groq) | LLM for private, Reddit and public text | `GROQ_API_KEY` | OK with limits | ok |
| [Gemini](#gemini) | LLM for public text only | `GEMINI_API_KEY` | OK as planned | ok |
| [OpenRouter](#openrouter) | Nothing: on no route since D-76 (no free model answered a page in time) | `OPENROUTER_API_KEY` | OK as planned | see [OpenRouter](#openrouter) |
| [Cerebras](#cerebras) | Nothing while it answers 402: skipped with no call | `CEREBRAS_API_KEY` | **Not OK**: no free tier | failed (HTTP 402) |
| [Mistral](#mistral) | LLM for public text only | `MISTRAL_API_KEY` (+ 4 settings) | OK as planned | ok |
| [DeepSeek](#deepseek) | Nothing: on no route since D-76 (needs a paid balance) | `DEEPSEEK_API_KEY` | OK with limits: public text only, granted balance only (D-63, D-11) | see [DeepSeek](#deepseek) |
| [Serper](#serper) | Web search results with links | `SERPER_API_KEY` | OK with limits | ok |
| [Reddit](#reddits-own-api) | Community evidence | archives: none; own API: `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` | Own API: **not OK** (closed to us); archives in use | skipped (no keys) |
| [YouTube](#youtube) | Video titles, descriptions, comments | `YOUTUBE_API_KEY` | OK with limits (no transcripts) | ok |
| [Jina Reader](#jina-reader) | Reads public web pages as text | `JINA_API_KEY` (optional) | OK with limits | ok |
| [Firecrawl](#firecrawl) | Reads the pages Jina can't, and backs up Serper (US-38); searches for and reads store pages (US-24) | `FIRECRAWL_API_KEY` (optional) | OK with limits (D-62, D-99) | `smoke_sources --readers` |
| [Google Safe Browsing](#google-safe-browsing) | Checks a store page before a link to it is shown (US-24, D-99) | `SAFE_BROWSING_API_KEY` (optional) | OK: free for non-commercial use | none: checked in the live check |
| [Hugging Face](#hugging-face) | Downloads public models (ML track) | `HF_TOKEN` (optional) | OK as planned | skipped (no token) |
| Supabase | The database (optional) | `DATABASE_URL`, `DB_TIMEOUT_SECONDS` | see [database.md](database.md) | checked by `GET /api/health` |
| [Supabase Auth admin](#supabase-auth-deleting-an-account-us-11-p-43) | Deleting a shopper's account (US-11) | `SUPABASE_SECRET_KEY` (backend only) | OK as planned (read 21 Nov 2026) | none: Om checks it by hand on a test account |
| Google Colab | GPU notebooks (ML track) | none | not checked | not part of the smoke test |

## Smoke test

### One command for every service

From `backend/`, with the backend's virtual environment active and your keys in the root `.env`:

```bash
python -m scripts.smoke_apis                       # every configured service except Serper
python -m scripts.smoke_apis --only groq,youtube   # just these services
python -m scripts.smoke_apis --include serper      # also Serper: each run uses one of its 2,500 free queries
python -m scripts.smoke_apis --measure-extraction  # one Groq call the size of a full Reddit source
```

Each service gets the cheapest call that proves its key works:

- **LLMs** (Groq, Gemini, OpenRouter, Cerebras, Mistral): one call through the app's own provider client and
  `backend/config/models.yaml`, with the fixed public prompt "Reply with the single word OK." and 5 output tokens.
  It passes if the reply contains OK. Reasoning models (gpt-oss, nemotron) can spend 5 tokens thinking and send no
  text; only then is the call repeated once with a 200-token cap, and the note says so. Groq gets one call per pool
  model, with a row each, straight at the 200-token cap. Each model's rate-limit headers are compared with
  models.yaml, and any difference is printed in its row. **The headers win:** update the config to match them.
- **Serper:** one search, only with `--include serper`.
- **YouTube:** `videos.list` for one public video (1 quota unit). Never `search.list`.
- **Reddit's own API:** only when `REDDIT_CLIENT_ID` and `REDDIT_CLIENT_SECRET` are set: an app-only token, then one
  listing with `limit=1`, with the User-Agent Reddit requires. Never the keyless `.json` or RSS feeds.
- **Jina Reader:** reads `https://example.com` (with `JINA_API_KEY` if set; it also works without one).
- **Hugging Face:** `whoami`, which also shows whether the token is read-only.

A service with no key is "skipped (not configured)", never a failure. Each call gets at most 20 seconds, and one
failing never stops the others. It prints a table (service, status, latency, note) and any rate-limit headers, and
exits 0 if every configured service passed, 1 if any failed. It never prints a key, and the prompt is fixed public
text, so it is safe for every provider, including those that train on inputs. The tests run offline in CI; the
real run is marked `live` (`RUN_LIVE_TESTS=1 pytest -m live tests/live -q`).

### Last run: 3 November 2026

`python -m scripts.smoke_apis --include serper` on the demo laptop (Windows 11), then the LLM rows again after a
fix to the reasoning-model retry:

| Service | Status | Latency | Note |
|---|---|---|---|
| Groq | ok | 922 ms | `openai/gpt-oss-120b`, needed the 200-token retry (it reasons first). Headers: 1,000 requests a day, 8,000 tokens a minute |
| Gemini | ok | 1,625 ms | `gemini-3.5-flash`. No rate-limit headers sent |
| OpenRouter | ok | 3,797 ms | `nvidia/nemotron-3.5-lightning:free`, needed the 200-token retry |
| Cerebras | failed | 422 ms | HTTP 402: the account needs a plan or credits |
| Mistral | ok | 1,031 ms | `ministral-8b-latest`. Headers: 188 requests and 625,000 tokens a minute |
| Serper | ok | 2,406 ms | 9 results, 1 credit used |
| Reddit | skipped | - | no `REDDIT_CLIENT_ID` and `REDDIT_CLIENT_SECRET` |
| YouTube | ok | 188 ms | `videos.list`, 1 quota unit |
| Jina Reader | ok | 2,797 ms | read example.com with `JINA_API_KEY` |
| Hugging Face | skipped | - | no `HF_TOKEN` |

Exit code 1, because of Cerebras.

### Last measured: 7 November 2026

`python -m scripts.smoke_apis --only groq`, one call per pool model:

| Model | Status | Latency | Limit headers | After this one call |
|---|---|---|---|---|
| `openai/gpt-oss-120b` | ok | 20,859 ms | 1,000 requests a day, 8,000 tokens a minute | 999 requests, 7,709 tokens left |
| `openai/gpt-oss-20b` | ok | 531 ms | 1,000 requests a day, 8,000 tokens a minute | 999 requests, 7,709 tokens left |
| `qwen/qwen3.8-27b` | ok | 94 ms | 1,000 requests a day, 8,000 tokens a minute | 999 requests, 7,769 tokens left |

The headers match models.yaml. Each model shows 999 requests left after its own single call, so the three limits
are separate: shared limits would have read 999, 998 and 997.

That first call's 20,859 ms was not `openai/gpt-oss-120b`'s usual speed. Three more tiny calls to it, the first on a
new connection, took 990, 1,206 and 1,391 ms: a middle value of 1,206 ms. The slow call was most likely a stalled IPv6 connection:
see [IPv4 only](#ipv4-only-force_ipv4-in-modelsyaml).

`python -m scripts.smoke_apis --measure-extraction`, one call on `openai/gpt-oss-120b`, using the hand-written Reddit
fixtures repeated up to `MAX_SOURCE_CHARS`:

| | Tokens |
|---|---|
| Input | 2,969 |
| Output | 247 |
| **Used** | **3,216** |
| Planned the wrapper's way (its input estimate plus 1,024 of output) | 5,129 |

That was 7 November. The script now sends what extraction sends: its prompt, its message with a laptop's criteria, a thread
capped to 3,000 tokens, its output request, its reasoning settings and its time limit. So a new measurement matches a real
call and won't match this table.

`reddit_tokens_per_search` is **18,000**: 75% of the pool's 24,000 tokens a minute, which leaves each member about
2,000 for shoppers' calls. An intake call plans about 1,700.

That day's pool counted planned tokens, so each member took one full-size source a minute, and the pool about 3.

Extraction (US-14) asks for 1,200 tokens of output on Reddit calls, for the reply and the thinking the reasoning models do
first. A thread near its prompt's limits (10 claims and 15 mentions) can still be cut off, but asking for more would stop a
full-size source fitting a member's minute. It keeps 2,000 of each member's 8,000 free for shoppers, so a member has 6,000
for it. With a laptop's 8 criteria in the prompt:

| Source | Planned | Per member | Pool, per minute | In 18,000 |
|---|---|---|---|---|
| Full size (3,000 tokens) | 5,697 | 1 | **3** | 3.2 |
| Short thread (250 tokens, with its title) | about 2,960 | 2 (1 since D-76's Reddit lane) | 6 (3 since D-76) | 6 |

A smaller output request can't lift the full-size number. Two calls would need 3,000 each, and the input estimate alone
is about 4,500. While the Reddit budget counted what calls hold, a search read 3 full threads or about 6 short ones, of
the 20 or so research finds. It now counts real use: see below.

#### What Groq counts (9 November 2026)

Pairs of calls with a short answer, read through `x-ratelimit-remaining-tokens`. The minute refills about 133 tokens a
second, so each fall is net of whatever came back before the header was read. The last column is what a prompt plus a whole
request would come to.

| Model | Requested output | Prompt + reply | Remaining afterwards | Fell by | Prompt + request |
|---|---|---|---|---|---|
| `openai/gpt-oss-120b` | 64 | 106 | 7,858 of 8,000 | 142 | 142 |
| | 4,000 | 106 | 7,516 | 342 | 4,078 |
| `openai/gpt-oss-20b` | 1,200 | 95 | 7,666 of 8,000 | 334 | 1,278 |
| | 1,200 | 95 | 7,617 | 49 | 1,278 |

In three of these four, the fall is far below the whole request and nearer real use. The first row can't tell the two
apart: at a request of 64 they differ by only 36. Groq doesn't charge exactly real use either, as a first call can cost more.
Two recordings in `tests/fixtures/recorded` show that, each asking for 1,024: `laptop_coding_70k` fell by 1,638, exactly its
prompt plus request, for a real use of 989, and `research_laptop_coding_70k` fell by 1,074 for a real use of 906. So real
use is the better count, not an exact one. This rests on few calls, and `book_real_use` in models.yaml turns it off if 429s
appear.

The pool now holds a call's input and whole requested output while it runs, then books what it really used. A failed call
books nothing, unless its reply reports what it used: a reply with no text was still charged for. A reply with no token
counts keeps what was held. Bulk work with no room looks again every half second while a running call could still free
enough. A shopper's call doesn't wait for this, as its fallback is quicker.

**This doesn't change how many full-size threads fit a minute: still 3.** A full-size thread really uses about 3,600
tokens, but the next one must hold 5,697, and a member has 6,000 above the reserve. Even with no reserve, 3,600 + 5,697 is
over the 8,000, and even with a perfect estimate, two come to 7,200. It helps when a call uses far less than it holds, such
as a thread with little to say. Only a smaller source cap would change the full-size number.

A live extraction run on 9 November 2026 backs this up at real size. After two calls on each member, the pool counted 2,805,
2,938 and 3,925 tokens. Groq's own count, 8,000 less `x-ratelimit-remaining-tokens`, read 2,707, 3,376 and 3,682, and no
Groq call got a 429.

The 18,000 Reddit budget counts real use the same way: a call's whole request counts while it runs, then what it used.
`book_real_use` turns both back to holds. A thread with no room waits up to 5 seconds while running calls could still free
enough, and that wait comes off its call's time limit. In a fresh run on 9 November 2026, 8 threads really used 10,718 of the
18,000, so the budget no longer sets the limit. The pool's minute does: at about 2,500 held and 1,300 used, each member takes
3 a minute, and 10 more threads could not be read.

In live runs on short threads (9 November 2026), `openai/gpt-oss-120b` and `qwen/qwen3.8-27b` answered in 391 to 783
tokens. `openai/gpt-oss-20b` used all 1,200 on the same kind of thread, so its replies were cut off and that source was
lost.

So extraction now asks these models to think less, per task in models.yaml (`task_settings`): `reasoning_effort` `low` and
`include_reasoning` false on the two gpt-oss models, and `reasoning_effort` `none` on qwen. No other task sends these.
With them, five Reddit threads came back in 16 to 396 output tokens, and none was cut off. `openai/gpt-oss-20b` answered both
of its threads in 25 tokens with no claims, so two threads can't yet show whether low effort makes it miss any.

A search result that holds only a snippet stays a source and a link, but isn't sent to extraction: earlier live runs spent
20 calls a search on them and got no claims. A page that was fetched is read as before.

Public calls to Gemini, Mistral and OpenRouter aren't booked against the pool, so they ask for 2,000. A public page
that Groq reads as the last resort is booked against the pool and asks for 1,200 (`public_output_tokens`, F-6). A
live reply used 566 on 15 mentions alone. Gemini's
thinking is as low as it goes (`reasoning_effort: minimal` in models.yaml; Flash Lite has no `none`), because it counts
against the output limit. On `gemini-3.5-flash`, on a public page with a 1,577-token prompt and a limit of 1,200, thinking
used 1,245 tokens and the reply was cut off at 43. With it off, the
same call stopped normally at 566 tokens, in 5 seconds. The longest reply seen with it off was 1,147 tokens.

### Run the LLM smoke test

With your LLM keys in `.env`, run from `backend/`, with its virtual environment active:

```bash
python -m scripts.smoke_llm
```

It sends one tiny JSON request (fixed public text) to each provider that has a key, Mistral included, through
the same adapter and settings the app uses, and prints a table: provider, model, whether it trains on inputs,
works (yes/no/skipped), latency, tokens used, and the provider's rate-limit response headers. Then it prints our
own limits for each provider that has one: requests and tokens a minute, tokens a day, and OpenRouter's requests a day.
Each call carries extraction's `task_settings` for its model, so a model that refuses them shows up here and not in a
search. It never prints a key, calls real
APIs (so it never runs in CI), and always exits 0.

Then copy what you saw into the results table below and into `backend/config/models.yaml` (model name,
context window, output limit), and remove the `# UNVERIFIED` comment above each row you confirmed.

### Run the Reddit archive smoke test

No key is needed. From `backend/`, with its virtual environment active:

```bash
python -m scripts.smoke_sources                               # one request per archive
python -m scripts.smoke_sources --sample "laptop for coding"   # also a real search, 4 requests per archive
```

It asks each archive for the newest post in r/laptops, through the same HTTP layer the app uses, and prints
whether it works, the latency and the date of that post (how far behind the archive is). `--sample` also runs the
app's own thread search and comment read for the laptop subreddits and prints counts, dates and permalinks. It
never prints a username, never touches the app's cache, and always exits 0. The live tests do the same check as a
pass or fail: `RUN_LIVE_TESTS=1 pytest -m live tests/live -q` (never in CI).

## Each service

Free limits are as the provider's own page states them, on the date read; the smoke test row says what our key
actually saw. Quotes are copied from the provider's page.

### Groq

- **Used for:** LLM calls with private, Reddit and public text. It is first for private text.
- **Sign up:** [console.groq.com](https://console.groq.com) → API Keys. **Env:** `GROQ_API_KEY`.
- **Free limits** ([rate limits](https://console.groq.com/docs/rate-limits), 7 Nov 2026): `openai/gpt-oss-120b`,
  `openai/gpt-oss-20b` and `qwen/qwen3.8-27b` each have 30 requests a minute, 1,000 a day, 8,000 tokens a minute and
  200,000 tokens a day. The page calls these "the base limits for the Developer plan" next to a Free plan tab, so
  treat them as the most we get. Smoke test: the headers said 1,000 requests a day and 8,000 tokens a minute for all
  three, which matches. `x-ratelimit-limit-requests` counts a day, and `x-ratelimit-limit-tokens` counts a minute.
  `qwen/qwen3.8-27b` is a preview model, so Groq may withdraw it.
- **Terms** ([services agreement](https://console.groq.com/docs/legal/services-agreement), last modified 22 Jun
  2026; [your data](https://console.groq.com/docs/your-data)): "Groq is not permitted to use Inputs or Outputs for
  training or fine-tuning" (section 4.2), and "By default, Groq does not retain customer data for inference
  requests." Reliability and abuse logs may be kept for up to 30 days; Zero Data Retention can be switched on in
  Data Controls. It is for developers building apps; no reselling.
- **Verdict: OK with these limits:** about 1,000 requests a day per model. Switching on Zero Data Retention is a team
  decision.
- **If it fails:** private and Reddit text has no other provider, so the stage uses its own fallback: keyword rules
  for intake, fixed criteria sets for criteria, and skipping the source for extraction. Each model has its own
  limits, so one model failing leaves the other two working ([the model pool](#the-model-pool-pool-in-modelsyaml)).

### Gemini

- **Used for:** LLM calls with public text only. It is first for long public inputs (1M-token window).
- **Sign up:** [aistudio.google.com](https://aistudio.google.com) → Get API key. **Env:** `GEMINI_API_KEY`.
- **Model:** `gemini-3.5-flash-lite`, first for a long public call a shopper waits on, then Mistral, then Groq. Public
  bulk work takes turns between Gemini and Mistral; Groq is the last resort after both (F-6, D-76).
- **Free limits now in use (D-76, 18 Nov 2026), to confirm in AI Studio by the key's owner:** Gemini 3.5 Flash Lite at
  10 requests a minute, 250,000 tokens a minute and 500 requests a day. The source is scriptbyai.com's "Gemini API Free
  Tier Limits" (modified 13 Nov 2026), a third-party page: Google's own rate-limit page (updated 28 Oct 2026)
  publishes no free-tier numbers and points to AI Studio. The 500 a day is now counted (`requests_per_day`). The same
  page lists Gemini 3.8 Flash as free at 5 requests a minute, 250,000 tokens a minute and 20 a day. It is not added:
  outside Groq's pool, the app paces a provider's models together by the provider's limits, so 3.8 Flash would share
  Flash Lite's 10 a minute and 500 a day, and nothing would hold it to its own 5 and 20. Adding it needs per-model
  limits for providers outside the pool, in `app/llm`.
- **Free limits read earlier** (9 Nov 2026): Google's [public page](https://aistudio.google.com/docs/rate-limits) lists no
  numbers for this tier. [AI Studio's page](https://aistudio.google.com/rate-limit), signed in, lists Gemini 3.5 Flash Lite
  at **15 requests a minute, 250,000 input tokens a minute and 500 requests a day**. Other Flash models there have 5, 250,000
  and 20. Daily quotas reset at midnight Pacific time. Gemini sends no rate-limit headers.
- **Thinking:** `reasoning_effort: minimal`. Flash Lite answered HTTP 400 to `none` on all 8 calls, and to `minimal` it
  answered at once.
- **Pacing:** `requests_per_minute` and `tokens_per_minute` in models.yaml. A bulk call with no room waits if that still
  leaves a full attempt's time (up to 5 of the stage's 15 seconds), and otherwise goes to the next provider on its route
  with no call to Gemini. The 500 a day isn't paced: a 429 from it cools Gemini down, and calls move on.
- **Live check** (9 Nov 2026): 10 review pages started together, from the caches. Flash Lite answered all 10 with no 429, in
  1.2 to 3.2 seconds each, and 4 of the pages gave 11 claims. On `gemini-3.5-flash` at 5 a minute the same pages gave 5
  answers, and the other 5 moved on: Mistral timed out twice at the 9-second attempt limit and answered one 429, and 2
  OpenRouter calls had not answered by the stage's limit. So those two are weak backups for a burst.
- **Terms** ([Gemini API terms](https://aistudio.google.com/docs/terms), effective 23 Mar 2026): on the unpaid tier,
  what we send is used to improve Google's products, and "human reviewers may read, annotate, and process your API
  input and output." Also: "Do not submit sensitive, confidential, or personal information to the Unpaid Services."
- **Verdict: OK as planned:** public text only (`trains_on_inputs: true`).
- **If it fails:** the next provider in the public route. The free tier sometimes answers HTTP 503 when busy.

### OpenRouter

- **On no route since 18 Nov 2026 (D-76, approved 17 Nov; S4-31).** No `:free` model answered a short public page as extraction sends it
  within extraction's 15 seconds. The check sent one made-up review page, at 15:48 UTC (21:18 IST), with the app's own
  extraction prompt and a 2,000-token answer, and nothing else:

  | Model | Result |
  |---|---|
  | `nvidia/nemotron-3.5-lightning:free` (the model we used) | no full reply in 15 s |
  | `google/gemma-4-31b-it:free` | HTTP 429, after 0.6 s |
  | `inclusionai/ling-3.2-flash:free` | no full reply in 15 s |
  | `baidu/ernie-5.5-flash-preview:free` | a reply with no message text, after 10.3 s |

  The entry stays in `models.yaml`, unused, so it can come back by a team decision after a new check.
- **Used for, until then:** LLM calls with public text only, always last: the fallback after Gemini, Mistral and Groq, for a shopper's
  call and for public bulk work alike (`rotates: false`). It takes no turn in the rotation, because its free models
  allow 50 requests a day and answer slowly. Paced at 20 requests a minute, and its 50 requests a day are counted
  (`requests_per_day`), so a call past them is skipped instead of earning a 429.
- **Sign up:** [openrouter.ai](https://openrouter.ai) → Keys. **Env:** `OPENROUTER_API_KEY`.
- **Free limits** ([limits](https://openrouter.ai/docs/api-reference/limits), 3 Nov 2026): 20 requests a minute on
  `:free` models; 50 a day until the account has bought at least 10 credits, then 1,000 a day. Smoke test: ok, in
  about 4 s.
- **Terms** ([privacy and logging](https://openrouter.ai/docs/features/privacy-and-logging)): whether prompts are
  used for training depends on the model's host. OpenRouter says prompts "will not be trained on, but there are
  exceptions." Hosts that train can be blocked for the account or per request; we have not confirmed which host
  serves our model.
- **Verdict: OK as planned:** public text only, about 50 requests a day.
- **If it fails:** it is last, so the stage uses its own fallback.

### Cerebras

- **Used for:** nothing while it answers 402. It is skipped with no call.
- **Sign up:** [cloud.cerebras.ai](https://cloud.cerebras.ai). **Env:** `CEREBRAS_API_KEY`.
- **Free limits** ([rate limits](https://inference-docs.cerebras.ai/support/rate-limits),
  [pricing](https://cerebras.ai/pricing), 3 Nov 2026): Cerebras "doesn't currently offer a no-cost tier that renews
  automatically". A new account gets a one-time $5 credit, valid 30 days, after adding a verified payment method;
  during it, `gpt-oss-120b` allows 5 requests a minute and 1M tokens a day. Smoke test: HTTP 402, the account needs
  a plan or credits.
- **Terms** ([terms of service](https://cerebras.ai/terms-of-service), [privacy policy](https://cerebras.ai/privacy-policy),
  both 27 Aug 2024): Cerebras gets no right to use our content "for the purpose of training or fine-tuning models",
  and "We do not retain inputs and outputs."
- **Verdict: Not OK: fallback is Groq alone** for private and Reddit text, then each stage's own fallback. Its data
  terms are fine; the problem is cost. Whether to add a card for the trial credit is a team decision for Om.
- **While it answers 402:** `available: false` in models.yaml, so it is skipped with no call. It left the private and
  Reddit routes on 7 Nov 2026 and the public long route on 9 Nov 2026. Its "trains on inputs" flag stays. If the
  account gets credits, set `available: true`, run the smoke test, and put it back in those routes as a team decision.

### Mistral

- **Used for:** LLM calls with public text only. It is first for short and medium public jobs.
- **Sign up:** [console.mistral.ai](https://console.mistral.ai) → API Keys. **Env:** `MISTRAL_API_KEY`, plus
  `MISTRAL_MODEL`, `MISTRAL_RPM`, `MISTRAL_RPS`, `MISTRAL_TPM` and `MISTRAL_DAILY_TOKENS` (see "Mistral" under LLM
  routing).
- **Free limits** ([plan tiers](https://docs.mistral.ai/admin/user-management-finops/tier), 3 Nov 2026): shown only in
  the Admin Panel → API → Limits. **The rate-limit headers of a live reply on 10 Nov 2026 said 2 requests a minute and
  40,000 tokens a minute** for `ministral-8b-latest` (`x-ratelimit-limit-req-minute: 2`,
  `x-ratelimit-limit-tokens-minute: 40000`, read with `python -m scripts.smoke_apis --only mistral`). On 3 Nov 2026 the
  same headers had said 188 requests and 625,000 tokens a minute, so the limits changed; read them again if Mistral
  answers 429s.
- **Terms** ([help article](https://help.mistral.ai/en/articles/347617)): on the free plan "we may use your data
  (input and output)" for training. An opt-out exists in the admin console's Privacy page, and "Vibe and API opt-out
  toggles are separate."
- **Verdict: OK as planned:** public text only, because we cannot prove the opt-out is set for our key.
- **If it fails:** the next provider in the public route.

### DeepSeek

- **On no route since 18 Nov 2026 (D-76, approved 17 Nov; S4-31):** free tiers only, and DeepSeek has none; it needs a paid balance,
  and S4-29's live run found none (HTTP 402 on every call). The entry stays in `models.yaml`, unused.
- **Used for, until then:** LLM calls with public text only (US-46, D-63): the public fallback after Gemini and Mistral,
  before Groq. It takes no turn in bulk work's rotation (`rotates: false`), to protect its balance.
- **Base URL and model** (from [DeepSeek's API docs](https://api-docs.deepseek.com), 11 Nov 2026):
  `https://api.deepseek.com` and `deepseek-flash`. **Env:** `DEEPSEEK_API_KEY`, and `DEEPSEEK_DAILY_TOKENS` to
  change the daily budget.
- **JSON mode:** on. DeepSeek's [JSON output guide](https://api-docs.deepseek.com/guides/json_mode) (read 13 Nov 2026)
  lists `response_format: {"type": "json_object"}`, and asks for the word "json" in the prompt; the wrapper's fixed
  instruction always has it. Replies are still checked against the schema.
- **Limits** ([rate limit page](https://api-docs.deepseek.com/quick_start/rate_limit), read 13 Nov 2026): no requests or
  tokens a minute are published, only how many requests may run at once (2,500 for `deepseek-flash`); past that it
  answers HTTP 429, which cools it for 60 to 120 seconds like any provider. So models.yaml sets no per-minute limits
  for it. The daily budget is 500,000 tokens, the team's choice (D-63).
- **Money (D-11):** DeepSeek describes no free tier ([pricing](https://api-docs.deepseek.com/quick_start/pricing),
  11 Nov 2026), and a granted balance is used first. No payment method is ever added. HTTP 402 (insufficient balance)
  switches it off for the rest of the run with one warning in the log, and it is never retried, so it never spends
  money that isn't a granted balance.
- **Terms** ([privacy policy](https://cdn.deepseek.com/policies/en-US/deepseek-privacy-policy.html), last updated
  10 Feb 2026, read 11 Nov 2026): data may be used to train its models, and it is stored in the PRC. So
  `trains_on_inputs: true`: public text only, and the loader refuses it in a private or Reddit route.
- **Smoke test:** `python -m scripts.smoke_apis --only deepseek` makes one call and reports ok, "HTTP 402, no balance",
  or the error.
- **Verdict: OK with limits:** public text only, on a granted balance only.
- **If it fails:** the next provider in the public route.

### Serper

- **Used for:** web search results that link to review sites, Reddit threads and videos (US-12).
- **Sign up:** [serper.dev](https://serper.dev), no card needed. **Env:** `SERPER_API_KEY`.
- **Free limits** ([serper.dev](https://serper.dev), 3 Nov 2026): 2,500 free queries in total, once, not each month.
  Smoke test: one search, 9 results, 1 credit used.
- **Terms** ([terms](https://serper.dev/terms), updated 29 May 2024): "Serper is a business-to-business service and
  does not provide end-user (consumer) services." Do not "Mirror the materials on any other server as-is with
  no-value-added", do not misrepresent where results come from, use one account, and don't get around the limits.
- **Verdict: OK with these limits:** 2,500 queries in total, so cache searches for 24 hours (build rule 7) and show
  results only inside our own analysis, with their links.
- **Our limits** (`backend/config/research.yaml`): at most 6 queries a search, 60 a day and 2,400 in total, and 5 a
  second, which is our own choice because Serper's docs give none we could confirm. See [Research](#research-us-12-us-27).
- **If it fails or runs out:** research carries on with the Reddit archives, and `coverage_note` says web search and
  review sites were unavailable. A query already in the 24-hour cache still answers.

#### Serper shopping (US-24)

- **Used for:** the current price, store and buy link for the top 3 shown products (`app/research/shopping.py`,
  `app/commerce/`).
- **The request:** `POST https://google.serper.dev/shopping`, the key in the `X-API-KEY` header, body
  `{"q": "<brand and model>", "gl": "in", "hl": "en"}`, a 10-second timeout.
- **Each result** holds `title`, `source` (the store), `link`, `price` (text, such as "₹64,990"), `delivery`,
  `imageUrl`, `rating`, `ratingCount`, `offers`, `productId` and `position`.
- **Checked on 15 Nov 2026:** serper.dev's own page shows a shopping answer with these fields, its links on the stores'
  own sites (a US example). The page doesn't show the request (its playground needs a browser), so the endpoint and
  header are the ones `/search` has used since US-12. The S4-14 live run confirmed them.
- **For India the links are Google's** (the live run, 15 Nov 2026): every `link` for `gl: in` was a Google Shopping
  page for that store's offer (`www.google.com/search?ibp=oshop&...&prds=...`), never the store's own page. A recorded
  answer is in `backend/tests/fixtures/commerce/serper_shopping_in.json`.
- **Our limits:**
  - at most 3 shopping queries a search, one for each of the top 3 products, sent in parallel;
  - then at most 3 store-page searches, one for each priced product with a Google Shopping link (below): Firecrawl
    first, so most of them cost Firecrawl credits, not Serper units;
  - each request counts one Serper unit in the same 60 a day and 2,400 in total as web search (`usage.json`), and a
    retry counts too;
  - commerce's own cap is 6 a search (`research.yaml`);
  - **category-wide searches (S6-3, D-104):** before enrich's per-product price look-ups, at most 2 shopping queries
    built from the category's own label in `categories.yaml` and the budget's number ("laptop under 70000", then
    "best laptop under 70000"), only while more products are unpriced than the per-product look-ups left could reach,
    and only for a category the lexicon lists (never the shopper's own words). Each one sent counts inside enrich's 6
    a search. Every listing is matched to every kept product with commerce's exact-model check; one naming two
    products, or a RAM or storage the product doesn't come in, is used for neither. Commerce reuses the listings
    matched to a top product instead of searching for it again. Serper's docs (read 30 Nov 2026) give no page or count
    option for `/shopping`: docs.serper.dev did not resolve, and serper.dev doesn't describe the endpoint; one answer
    holds about 40 listings;
  - an answer is cached with the time it was fetched; the research cache keeps search answers up to 23 h 16 m, so a
    cached price keeps its true age.
- **Retries (S4-12's rule):**
  - a timeout, a 5xx or a broken connection is tried once more;
  - a 429 only after the wait it states;
  - never another 4xx;
  - only while the answer can still be used: a shopping look-up's until the look-ups' 12 seconds are up, a store-page
    search's until commerce's 15 seconds are.
- **What is kept:** only listings whose title names the product's brand and model, together and in order, with their
  model codes agreeing (the match stage's own parsing, never fuzzy). Accessories "for" the model and second-hand
  listings are refused. Prices are read by the same reader as US-17; an unreadable price is no price. A price above the
  budget is flagged (DR-01), and every price carries its as-of time (DR-04).
- **Links (S4-26; D-99, 25 Nov 2026, which replaces D-67's store list as the gate):**
  - **Already the store's:** a store's own page is kept as it is, and a Google redirect to one is unwrapped.
  - **The store-page search, for any store:** for each of the top 3 priced products with a Google Shopping offer link
    (all India gets), one search for the exact model: its brand and name, such as `HP Victus 15`, with no `site:` and
    nothing the shopper typed. Firecrawl search first; Serper web search when Firecrawl has no key, no room or fails.
    Each is cached 24 hours.
  - **Which result is the store's:** its host is the store's own site, with `www.` or `m.` at most: the domain the
    offer shows (`gadgetsclub.in`), a known store's domain in `backend/config/stores.yaml` (`Amazon` is `amazon.in`), or
    a domain whose registered name is the store's name in letters and digits under `.in`, `.co.in` or `.com`
    (`Gadgets Now` is `gadgetsnow.com`; `GameLoot` is never `gameloot.shop`). A look-alike never is
    (`gadgetsclub.in.example.com`, `gadgets-club.in`), and each shop on shared hosting (such as `*.myshopify.com`) is its
    own site. Its title or address must name the model, each model code as a whole token: `X1504VA` never stands for
    `X1504VAP`, nor the reverse.
  - **The checks before a link is shown, all in code** (`app/commerce/store_pages.py`), any failure keeping the Google
    link: https only; never a site research never reads (Reddit, YouTube, social sites); never a login, account, cart,
    checkout or search page; robots.txt allows us, read as research reads it (the raw path, a crawl delay over
    `max_crawl_delay_s` refused, one retry, 5 seconds to arrive, kept 24 hours); [Google Safe
    Browsing](#google-safe-browsing) reports no threat; and the page is a product page. A known store's `product_path` proves that from the address, with no read. Otherwise the page is
    read by Firecrawl (`/v2/scrape`, format `rawHtml`, 1 credit), or Jina when Firecrawl has no room or fails: it must
    open with 200, stay https on the same registered domain after redirects, hold schema.org Product data (JSON-LD or
    microdata) and name the exact model in its title or its Product's name. The link shown is where the page ended;
    when that is another address, it passes the address checks (robots.txt and Safe Browsing included) itself.
  - **What stays:** the price and its time are still the shopping result's; the page's own price is never used.
  - **Kept verdicts:** per model and store host, in the research cache: a verified link or a failed check for a day
    (the cache keeps such entries a little under 24 hours), a Safe Browsing threat for 30 minutes (Google's terms). A
    reader or Safe Browsing that is down, a robots.txt that couldn't be read, or commerce's own time running out is
    never kept: the next search tries again.
  - **The known stores:** Flipkart, Amazon (`amazon.in`), Croma, Reliance Digital and Vijay Sales. A speed-up, not a
    gate: their `product_path` spares a read. Flipkart's and Amazon's page forms were seen live; a wrong one only means
    the page is read.
  - **One offer a store:** a store's own page and its Google Shopping link count as one store.
  - **No match:** the Google link stays, and the store is named "... via Google Shopping", so the page never passes it
    off as the store's own page.
  - **Refused:** any other Google link.
  - **Never:** the app never checks out for anyone.
- **If it fails or runs out:**
  - **Every look-up fails:** each product gets a store search link (a Google Shopping search) instead, and
    `coverage_note` says the prices step used a simpler fallback, with why (it took too long, the service was busy,
    refused the request, or could not be reached).
  - **1 or 2 of the 3 fail:** the others keep their prices, and `coverage_note` says how many couldn't be priced
    ("We couldn't check prices for 1 of the top 3 products, because the price search failed.").
  - **A store-page search or check fails, errs or is late:** that product's or offer's Google link stays; the others
    keep the pages found. With under 3 seconds of commerce's time left, no search is sent, and no check starts a
    request with under half a second left.

### Reddit's own API

- **Used for:** nothing yet. Reddit evidence comes from the archives (see "Reddit (US-12)" below), which need no key.
- **Env:** `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT`, only with `REDDIT_SOURCE=official`.
- **Access** (3 Nov 2026): Reddit's own policy and help pages could not be opened from our tools (HTTP 403), so
  none of this is confirmed from Reddit itself yet. Reddit requires approval before any API use. Self-service keys
  reportedly ended on 11 November 2025. A summary of Reddit's 8 October 2026 developer changelog says new public
  Data API access requests closed on 31 October 2026, and the remaining public access ends during 2027. **Open:**
  Jenish opens Reddit's Data API terms and that changelog in a normal browser and records here whether a request
  can still be sent, and the date it was sent.
- **Rate limit and User-Agent** (from the same summary and Reddit's archived API wiki): 100 queries a minute per
  client, and the User-Agent `<platform>:<app ID>:<version string> (by /u/<reddit username>)`.
- **Terms:** not read (see above). Training models on Reddit data needs Reddit's approval, which matches our rule:
  Reddit text is never used to train anything.
- **Verdict: Not OK: fallback is the archives,** plus search results that link to threads (titles and links only).
  Whether Reddit's terms allow our use of the archives still needs the same browser check.

### YouTube

- **Used for (US-38, `backend/app/research/youtube.py`):** 3 to 5 review videos a search, each one source: its title,
  its channel, its description and its top 20 comments by relevance (their text only). No transcript, ever.
  - **The calls, per search:**
    - one `search.list` (type video, relevance, `regionCode=IN`, a query built from the rubric's known words, never
      the shopper's text);
    - one `videos.list` for the chosen videos;
    - one `commentThreads.list` for each video.
    That is 1 search call and 6 units. A repeat search is served from the cache and costs nothing.
  - **The caps** (`config/research.yaml`), each with room for the one retry a failed call gets (US-31):
    - `youtube_search` is 2 a search (the call and its retry) and 80 a day: the team's choice, under the 100 allowed;
    - `youtube` (units) is 8 a search and 9,000 a day.
    Our day is UTC; YouTube's ends at midnight Pacific.
  - **Comments are read only while a whole call fits before the stage's deadline.** The videos already read are
    always returned.
  - **Comments are viewers' own words,** so a video with comments carries the reddit data class (P-23):
    - only Groq reads it (build rule 8);
    - it is cached no longer than Reddit text (under 24 hours);
    - it is stripped from a saved search (`retention.py`, by data class).
    Commenters are never named: their names and channels are never read. In a comment, an email or an @handle
    becomes "a viewer", and a link to any site becomes "a link". A video with comments off is a public source.
  - **Each video fits the source cap** (`max_source_tokens`): the description takes at most a third, and each comment
    is its own paragraph.
  - **Videos with comments take turns with Reddit threads,** because both share extraction's Reddit share and budget.
- **Sign up:** [Google Cloud console](https://console.cloud.google.com) → enable "YouTube Data API v3" →
  Credentials → API key, restricted to that API. **Env:** `YOUTUBE_API_KEY`.
- **Free limits** ([quota costs](https://developers.google.com/youtube/v3/determine_quota_cost), 3 Nov 2026):
  10,000 units a day. `videos.list` and `commentThreads.list` cost 1 unit; `search.list` has its own allowance of
  100 calls a day; `captions.list` costs 50 and `captions.download` 200. Smoke test: `videos.list` worked, 1 unit.
- **Terms** ([developer policies](https://developers.google.com/youtube/terms/developer-policies),
  [captions.download](https://developers.google.com/youtube/v3/docs/captions/download)): data fetched without a
  user's sign-in may be kept for at most 30 days, then "either delete or refresh the stored data". Pages must "make
  clear to the viewer that YouTube is the source". Captions can be downloaded only with the video owner's sign-in:
  "This method requires the user to have permission to edit the video." The policies also forbid getting API data
  with "any technology other than YouTube API Services", so transcript scrapers are out. A clause on creating "new
  or derived data or metrics" needs a careful read before the video story starts.
- **Verdict: OK with these limits:** titles, descriptions and comments only, **no transcripts**; refresh or delete
  stored YouTube data within 30 days; show YouTube as the source; at most 100 searches a day.
- **If it fails:**
  - **A failure, a cap or a quota error:** video evidence is skipped and the search goes on, and `coverage_note` says
    so ("YouTube ran out of quota.", "YouTube timed out." and so on).
  - **With no `YOUTUBE_API_KEY`:** YouTube is simply left out, with no note, as Firecrawl is.
  - Search results that link to videos (titles and links only) still work.

### Jina Reader

- **Used for:** the second step of the page reader chain (US-38): a review, maker or store page whose plain fetch
  fails (an error, a refusal, not HTML) or leaves under 500 characters after cleaning, which most likely means it
  needs JavaScript. Then Firecrawl, if Jina fails or is thin too. robots.txt is asked first, exactly as for a plain
  fetch. At most 10 pages a search (`caps.jina` in research.yaml). The source says `via: jina`.
- **Sign up:** [jina.ai/reader](https://jina.ai/reader); a key is optional. **Env:** `JINA_API_KEY`.
- **Free limits** ([Reader page](https://jina.ai/reader), 3 Nov 2026): 20 requests a minute without a key and 500
  with a free key (the same page's FAQ says 100, so plan for 100); "Every new API key comes with 10M free tokens!"
  Smoke test: read example.com with our key.
- **Terms** ([legal](https://jina.ai/legal), updated 4 May 2026; Elastic's terms now apply after it bought Jina):
  Jina "will only store Input or Output on its servers to the extent required", and it does not use request data
  for training (section 10.4). The same URL is cached for 5 minutes.
- **Verdict: OK with these limits:** public pages only. Never send reddit.com or youtube.com pages through it: that
  would be scraping under their rules.
- **If it fails:** Firecrawl is tried. If that fails too, the page is skipped and the coverage note names the readers;
  search snippets still give titles and links.

### Firecrawl

- **Used for** (US-38, D-62): the last step of the page reader chain, for a page Jina can't read either; a Reddit
  thread that search found but the archive didn't return (only with `REDDIT_SOURCE` on); and Serper's backup, when
  Serper errors, is capped for the day or has no credits. Its search answers become `web_search` snippets. Pages
  say `via: firecrawl`. Since D-99 (US-24), also commerce's store-page search (Firecrawl first, Serper as its backup)
  and the reading of a store page before a link to it is shown (format `rawHtml`, for the page's status, its address
  after redirects and its schema.org data).
- **Requests** (API v2, docs read 27 Nov 2026: [billing](https://docs.firecrawl.dev/billing),
  [rate limits](https://docs.firecrawl.dev/rate-limits), [map](https://docs.firecrawl.dev/features/map),
  [advanced scraping](https://docs.firecrawl.dev/advanced-scraping-guide),
  [scrape](https://docs.firecrawl.dev/api-reference/endpoint/scrape) and
  [batch scrape](https://docs.firecrawl.dev/api-reference/endpoint/batch-scrape)), with a Bearer key:
  - `POST /v2/scrape`: formats markdown, onlyMainContent true, maxAge 86,400,000 ms (our 24-hour page cache: a copy up
    to a day old costs less; Firecrawl caps maxAge at 7 days), location IN, a 10,000 ms timeout, and `proxy: basic`.
  - `POST /v2/search`: country IN, 10 results.
  - `POST /v2/map` (D-100 items 2 and 9): one site's own https address, `search` the product's name only, `limit` 20,
    no subdomains, location IN. Its links are kept 24 hours.
- **The reader ladder (US-38, D-100 item 1):** a plain fetch, then Jina, then a Firecrawl scrape, then a Firecrawl
  scrape with the page rendered. Each step goes only when the one before failed or gave too little text, all inside
  research's deadline.
  - **Rendered:** `waitFor` 2,000 ms for the page's scripts, then actions that only scroll down, with short waits.
  - **Never a click (a narrowing of D-100 item 1, approved by Om, 27 Nov 2026):** D-100 allowed scrolling and opening
    sections; the rendered step only scrolls and waits. A click on a section that isn't on the page (a
    "Specifications" tab, "show more") fails the whole scrape, and CSS can't pick a button by its words.
  - **When it goes:** only after a Firecrawl scrape that gave too little text, never after one that failed: a failing
    Firecrawl would otherwise spend a page on each step and its retry for one page. Tried once, never retried. Not
    with under 6 seconds left before the stage's deadline (research's, or enrich's reading window), checked again
    after the wait for a slot, and never longer than 15 seconds.
  - **Firecrawl's cache:** a rendered scrape asks for a fresh page (`maxAge` 0), as the plain scrape just read
    Firecrawl's copy, and is never kept there, as actions turn `storeInCache` off.
  - **The note:** the coverage note says how many hard pages each reader read, and how many after the page's scripts
    ran. A failed rendered step is named as Firecrawl's.
  - **Maps and robots.txt (Om, 27 Nov 2026):** robots.txt isn't read before a map, as a map asks Firecrawl for a
    site's addresses and reads no page. The page a map finds is read only after its site's robots.txt allows it.
- **Costs** (billing, read 27 Nov 2026):
  - **Scrape:** 1 credit, with or without actions and waitFor.
  - **Map:** 1 credit a call, however many links.
  - **Search:** 2 credits per 10 results, rounded up, and 1 for each page it scrapes.
  - **Batch scrape:** 1 credit a page.
  - **Every request asks for the basic proxy:** never Firecrawl's enhanced (anti-bot) proxy, which its default `auto`
    may step up to (D-100 item 7).
- **Map for a maker's page (D-100 item 2):** when a product's fact search found no maker's page, map looks on the
  maker's own site (`maker_domains:` in research.yaml) by the product's name. At most once a product, and its answer
  is kept 7 days in enrich's cache. The page it finds must name the model, and is read like any other. A map sent is
  one of enrich's 6 fact searches (US-41, Om 27 Nov 2026); one kept in enrich's cache, or refused before it left, is
  not.
- **Map for a store's own page (D-100 item 9):** when commerce's search found no page on an offer's store, map looks on
  that store's own site (`config/stores.yaml`, or the store's name) by the model's name. At most 3 a search, inside
  commerce's time. The address it finds then passes S5-16's same checks. The checks for different offers already run
  at once.
- **Search with its results scraped in one call (D-100 item 3):** used where a stage needs both, enrich's fact search
  (D-101). Research's backup search is not: the plain fetch reads its results for free, so a reading search would only
  cost more.
- **Batch scrape (D-100 item 4):** in the client (`batch_scrape`), not used.
  - **Why it doesn't beat single calls:** research reads at most 4 Firecrawl pages a search, so single calls fit inside
    10 a minute and 2 at once, and a batch runs the same 2 at once.
  - **The docs disagree:** the rate-limits page says a batch shares /crawl's 2 a minute, the billing page that it
    shares /scrape's 10.
  - **It also waits:** a batch is asynchronous, polled until done, which adds to a page's time. Switch it on only if a
    plan with more requests a minute makes stages wait for the minute.
- **Not used, and why (D-100 item 6):**
  - **LLM or JSON extraction** (+4 credits a page): claims must quote the page word for word, which extract does.
  - **Crawling whole sites:** map, then one targeted scrape, costs far less.
  - **Interact and agent:** billed by session time, and unpredictable.
- **Limits** ([rate limits](https://docs.firecrawl.dev/rate-limits), read 25 Nov 2026): the free plan allows 10
  requests a minute on /scrape and /search and 2 at once; Hobby 100 a minute and 5 at once. Past them, HTTP 429; out of
  credits, HTTP 402. A scrape is 1 credit (rawHtml costs no more); a search 2 credits per 10 results. Our pacing is in
  `firecrawl_limits:` in research.yaml (10 a minute, 2 at once, a 429 pauses it 60 seconds), never in the code: change
  it there if the plan changes.
- **Our caps** (`caps:` in research.yaml; D-99, Om's student credits, 25 Nov 2026; D-100, 27 Nov): 8 pages a stage's
  search (`firecrawl_pages`, 150 a day), shared by the ladder's two Firecrawl steps, and 30 credits a stage's search,
  300 a day and 9,000 in all (`firecrawl`), which also cover the search backup, maps and commerce's store pages.
  Research, enrich and commerce each count their own search's spend; the day and the total are shared. The total
  stops Firecrawl for good once reached. A full minute is not waited for, the page is skipped. Every page and search
  is kept 24 hours, so a repeat costs nothing.
- **Never sent:** YouTube, social sites, a logged-in page (login, account, cart, checkout, or HTTP 401), or a page
  robots.txt disallows: robots.txt is read before any reader. No CAPTCHA is solved and no stealth or anti-bot proxy is
  used. Only a public page's address and a product's name go to Firecrawl, never the shopper's words.
- **Reddit (D-53):** a thread read through Firecrawl is Reddit data: extracted only by Groq, with every username and
  profile link removed from its text, kept at most 24 hours, and sent with `storeInCache: false` so Firecrawl keeps no
  copy. The archive's copy is always preferred.
- **If it fails:** HTTP 401 or 402 switches it off for the rest of the run, and 429 cools it for a minute. The page is
  skipped and the coverage note names Firecrawl. Without `FIRECRAWL_API_KEY` it is simply not used.
- **Fact look-ups (US-41, D-101):** the first ranking's products 3 to 5 search Firecrawl with the top 3 results read in
  the same call (`POST /v2/search` with `scrapeOptions`: markdown, onlyMainContent, maxAge one day, no PDF parsing).
  Reddit and YouTube are left out of the search (`excludeDomains`, D-53). Firecrawl's `timeout` is the time left before
  the call's cut-off, and each result's read gets 2 s less, so one slow page comes back unread instead of making the
  whole reply late; with under 3 s left, nothing is sent. That costs 2 credits for the search and 1 for each result,
  5 in all, counted before it is sent, all or none; credits Firecrawl reports beyond those are counted after. It is
  never retried. A page that comes back is held to the rules a page read here is (robots.txt, and a maker's or review
  site's page, or another checked public page: D-102, below) and kept 7 days in enrich's cache; the search's list of pages is kept only when no read failed and no page was refused
  for a reason that may pass. While Serper's count for the day leaves fewer than 25 queries for research and commerce,
  every fact look-up goes this way; without a key, every one goes to Serper.
- **Which pages a fact may come from (US-41, D-102):** a maker's page first, then a review site's, then any other public
  page that names the exact model, its words whole and in order, with the quote found on it word for word. Another
  site's page is used only when no maker's or review page still being read could come instead. It has the lowest source
  tier, and the coverage note says how many facts came from other websites.
  - **Never:** Reddit, YouTube, a copy of either or an archive, a social site, a forum or Q&A site (even on a maker's
    or review site's own domain, and every site `config/trust.yaml` calls community), a store's page (`config/stores.yaml`'s
    and a code list, or a store's word in the address), or a login or checkout page.
  - **Only the open internet:** never an address such as `127.0.0.1`, `localhost`, a name with no dot or an internal one,
    or another port. Before anything goes to such a site, robots.txt included, every address its name resolves to must
    be public, at each redirect too.
  - **How it is read:** robots.txt is obeyed. It is read by a plain fetch, or as Firecrawl's search brought it back,
    never through Jina, and kept only in enrich's 7-day cache, never in research's.
  - **Its trust in verify:** a site no list names starts at web search's default trust (55), below maker and review
    pages, but above Reddit and store listings.
- **Which products are looked up (US-41, D-102):** the first ranking's top 5. When fewer than 5 rank, the rest come from
  decide's "can't tell" group: the fewest unknowns among the top weights first, then the score decide's own scoring
  would give them. Each one's own hold goes first: its price (a store listing), or a hard rule's known spec, such as
  RAM, searched by the key's own words. All in the same 6 searches and the one call.
- **Smoke test:** `python -m scripts.smoke_sources --readers` reads example.com through Jina and through Firecrawl
  (1 credit), printing statuses and lengths only.
- **Verdict: OK with these limits:** public pages, plus Reddit threads as above.

### Google Safe Browsing

- **Used for** (US-24, D-99): one check of a store page's address before a link to it replaces a Google Shopping link.
- **The request** ([Lookup API v4](https://developers.google.com/safe-browsing/v4/lookup-api), read 25 Nov 2026):
  `POST https://safebrowsing.googleapis.com/v4/threatMatches:find` with the page's address alone, threat types
  `MALWARE`, `SOCIAL_ENGINEERING`, `UNWANTED_SOFTWARE` and `POTENTIALLY_HARMFUL_APPLICATION`. The key goes in the
  `x-goog-api-key` header (Google's API key docs), never in the address, so no log can hold it. An empty answer means
  the address is on none of Google's lists; `matches` means it is.
- **Key:** `SAFE_BROWSING_API_KEY`, optional. Make one in a Google Cloud project with the Safe Browsing API enabled,
  and restrict it to that API.
- **Terms:** free, for non-commercial use only (this is a student project); the default quota is shown in the Cloud
  console. Google lets an address be treated as unsafe only on an answer at most 30 minutes old, so a threat verdict is
  kept no longer.
- **If it fails:** without the key the check is skipped, said once in the log, and the other checks still decide. An
  error, a timeout (3 seconds) or a reply we can't read keeps the Google link, and is not kept, so the next search asks
  again.
- **Verdict: OK** for this use.

### Hugging Face

- **Used for:** downloading public models (embeddings, NLI) for the ML track. Public models need no token.
- **Sign up:** [huggingface.co](https://huggingface.co) → Settings → Access Tokens → a "Read" or fine-grained read
  token. **Env:** `HF_TOKEN` (optional: only for gated models or higher download limits).
- **Free limits** ([rate limits](https://huggingface.co/docs/hub/rate-limits), table dated September 2025): per 5
  minutes, a signed-in free user gets 1,000 API calls, 5,000 file downloads and 200 page requests (500, 3,000 and
  100 without a token). Smoke test: skipped, no `HF_TOKEN`.
- **Terms** ([terms of service](https://huggingface.co/terms-of-service), [tokens](https://huggingface.co/docs/hub/security-tokens)):
  each model's own licence applies ("Open Source license terms are not intended to be replaced or overridden."). For
  tokens: "We also recommend using only fine-grained tokens for production usage."
- **Verdict: OK as planned:** a read-only token, and check each model's licence before using it.
- **If it fails:** models already downloaded keep working; download again later.

### Supabase Auth: checking a sign-in (US-30, P-24)

Read from Supabase's own documentation on 20 Nov 2026: [JWT signing keys](https://supabase.com/docs/guides/auth/signing-keys),
[JSON Web Token](https://supabase.com/docs/guides/auth/jwts) and [JWT claims](https://supabase.com/docs/guides/auth/jwt-fields).

- **Used for:** knowing who a signed-in shopper is. Google sign-in happens in the browser, through Supabase Auth and
  the publishable key (D-32). The browser then sends the access token to the backend as `Authorization: Bearer
  <token>`.
- **Env:** `SUPABASE_URL` only, the project's address. The backend holds no secret for this, and no key the browser
  has. Empty turns sign-in off: every caller is a guest.
- **How the backend checks a token** (`backend/app/auth/`):
  - **The keys:** the project's asymmetric JWT signing keys, from its JSON Web Key Set at
    `<SUPABASE_URL>/auth/v1/.well-known/jwks.json`. Supabase recommends ES256 (P-256) and also offers RS256 (RSA
    2048). The backend uses only those two, never a shared secret (HS256), which Supabase marks as not recommended for
    production.
  - **The checks:** the signature, with the key whose `kid` the token names; `exp` and `iat`, with 10 seconds' leeway;
    `iss` is `<SUPABASE_URL>/auth/v1`; `aud` is `authenticated`. It also checks the token is a signed-in user's:
    `role` is `authenticated`, `is_anonymous` is not true, and `sub` (the user's id) is a UUID.
  - **The cache:** the key set is kept at most 10 minutes. Supabase's edge caches the key set for 10 minutes and
    advises not caching it for longer, so key rotations and revocations are seen.
  - **An unknown key id** fetches the key set again once, for a key published after the cache was filled. A forged key
    id can't make it fetch more than once every 30 seconds. A fetch that fails is not retried for 30 seconds.
  - **While a refresh fails,** keys fetched less than 20 minutes ago stay in use. Supabase says its own caches clear
    every 20 minutes, so a revoked key is never trusted for longer than Supabase's own services might.
  - **A fetch has a hard 5-second deadline,** name lookup included, and runs outside the lock that guards the keys. A
    request that still has usable keys never waits for one.
  - **When the keys can't be fetched,** sign-in is unavailable: the user routes answer 503, and every other route
    treats the caller as a guest.
- **Before turning it on:** the project must use asymmetric signing keys (Supabase > Authentication > JWT Keys). With
  only the legacy shared secret, the key set is empty, so every sign-in is refused, and the user routes answer 503.
- **Free limits:** the key set address is public and served by Supabase's edge. The backend fetches it at most once
  every 10 minutes, plus a refresh for an unknown key id.
- **If it fails:** searches never need sign-in. A signed-in shopper is treated as a guest, so their search is saved
  under the session ID only, and `/api/me` answers 503 until the keys can be had again.

### Supabase Auth: deleting an account (US-11, P-43)

Read from Supabase's own documentation on **21 Nov 2026**:
[deleteUser](https://supabase.com/docs/reference/javascript/auth-admin-deleteuser),
[User Management](https://supabase.com/docs/guides/auth/managing-user-data) and
[Migrating to publishable and secret API keys](https://supabase.com/docs/guides/getting-started/migrating-to-new-api-keys).

- **Used for:** one thing, `DELETE /api/me`. It deletes the signed-in shopper's account, and the database's foreign keys
  then remove their requests, searches, profile and preferences (`on delete cascade`, docs/database.md).
- **Env:** `SUPABASE_SECRET_KEY`, a secret key (`sb_secret_...`, Supabase > Project Settings > API keys), next to
  `SUPABASE_URL`. Backend only, never in the browser or the frontend's settings (D-32). It bypasses row level security,
  so it is never logged, never printed and never committed; the settings object hides it from its own text. Empty:
  `DELETE /api/me` answers 503 and everything else works.
- **The method** (`backend/app/db/account_admin.py`):
  - **The call:** `DELETE <SUPABASE_URL>/auth/v1/admin/users/<user id>`, the Auth admin API's delete-a-user (the
    client libraries' `auth.admin.deleteUser`, which "requires a `service_role` key").
  - **A hard delete:** the body says `{"should_soft_delete": false}`. A soft delete is only on request, and it would
    leave the row in `auth.users`, so the foreign keys would remove nothing.
  - **The key goes on the `apikey` header only.** The docs: "You can't send a publishable or secret key in the
    `Authorization: Bearer ...` header. Send it on the `apikey` header instead." A secret key also answers 401 when
    used from a browser.
  - **A user already gone** (404) counts as deleted, so asking again after a lost answer is safe. Anything else is a
    plain 503.
- **What the docs warn:**
  - deleting a user doesn't sign them out: their token stays valid until it expires (ShopSense's own rows are gone by
    then, and `/api/me` answers 401 once the profile can't be made);
  - a user who owns Storage objects can't be deleted (ShopSense uses no Storage).
- **Around the call:** the database must answer first, or nothing is deleted (the result couldn't be checked). After
  the call, the backend reads back the user's rows in `requests`, `searches`, `profiles` and `preferences`, and
  answers 204 only when there are none. Rows left mean the user wasn't really deleted, so the answer is 503, never
  204.
- **Free limits:** one call per account deleted.
- **If it fails:** 503 and nothing is deleted. Om checks it by hand on a throwaway test account, never a real one.

## LLM routing (US-46)

Every LLM call says two things, and `backend/config/models.yaml` turns them into the providers to try, in order.

- **Data class**: what the prompt carries. Pick the most private thing in it.
  - `private`: the shopper's own words or preferences (their request, reply, use case, questions).
  - `reddit`: posts and comments from Reddit.
  - `public`: our own fixed text (prompts, category labels from our lexicon) or public web pages.
- **Difficulty**: how big the job is. `short` (small prompt and answer), `medium` (a longer answer, such as an
  explanation), `long` (a long input, such as many pages or comments).

**The one rule (build rule 8):** private and Reddit text only go to providers whose terms say they do not train
on what we send. The loader refuses a `routes` entry that breaks this, and the wrapper checks it again on every
call. If no allowed provider is left, the call raises `LLMUnavailable` and the stage uses its own fallback (for
intake, the keyword rules; for criteria, the saved or fixed criteria set). Reddit text is never used to train or
fine-tune any model of ours either.

### Routes (`routes:` in models.yaml)

| Data class | short | medium | long |
|---|---|---|---|
| private | xai, groq | xai, groq | xai, groq |
| reddit | xai, groq | xai, groq | xai, groq |
| public | xai, mistral, groq | xai, mistral, gemini, groq | xai, gemini, mistral, groq |

xAI (Grok) is paid and leads every route (`leads: true`): it is tried first for every task, and the providers after
it are the fallbacks. The Product Owner chose it on 3 December 2026, as the one exception to D-11.

Free capacity only (D-76, approved 17 Nov 2026): DeepSeek and OpenRouter are on no route (see their sections). Groq's free tier
has a small daily token allowance, so public work goes to Mistral and Gemini first, and Groq is kept for private and
Reddit text. Public bulk work reaches Groq only as the last resort (F-6, 10 Nov 2026): when neither Gemini nor Mistral
answers, only if a Groq model has room right now,
outside the shopper's reserve, and only within its public share (below). Such
a page asks for a 1,200-token answer (`public_output_tokens` in `pool:`) so that a page at the 3,000-token cap goes
whole, and a page that still can't go whole is skipped, never trimmed. Long public inputs start on Gemini for its 1M-token window. Groq in a route means all of its
models, in models.yaml order. Cerebras is skipped while it is unavailable, and no private or Reddit route may name an
unavailable provider.

### The model pool (`pool:` in models.yaml)

Each Groq text model is a member of the pool with its own limits. Read from
[Groq's rate-limits page](https://console.groq.com/docs/rate-limits) on 7 Nov 2026:

| Model | Requests a minute | Tokens a minute | Tokens a day | Requests a day | Window |
|---|---|---|---|---|---|
| `openai/gpt-oss-120b` | 30 | 8,000 | 200,000 | 1,000 | 131,072 |
| `openai/gpt-oss-20b` | 30 | 8,000 | 200,000 | 1,000 | 131,072 |
| `qwen/qwen3.8-27b` (preview) | 30 | 8,000 | 200,000 | 1,000 | 131,072 |

- **Rotation:** bulk work (`extract_claims`, `enrich_extract`) goes round every model its route allows, in turn (F-3,
  10 Nov 2026): Groq's three models for private and Reddit text (D-51), and for public text Gemini and Mistral.
  For public text Groq's models follow as the last resort, in their fixed order, taking no turn and never waited
  for (DeepSeek and OpenRouter are on no route since D-76). Each is paced by its own limits: these members by the
  table above, Gemini at 15 requests a minute, Mistral at 2 a minute and 40,000 tokens a minute (its headers,
  10 Nov 2026). A model whose window can't hold the prompt and its answer is
  skipped, and the next one takes the turn; a longer input still fits by being split into chunks, as before (public
  pages are capped at 3,000 tokens, so this is rare). Calls a shopper waits on keep the route's order, with the rest
  as backups.
- **Pacing:** each member counts its requests and tokens over the last minute: the input the wrapper measures plus
  the requested output while a call runs, then what it really used, or nothing if it failed. A member with no room is passed over for one with room. If all are busy, the call waits for
  the soonest slot, so it doesn't earn a 429. A public page on Groq, the last resort, never waits: with no room right
  now, the next provider is tried.
- **Time limit:** `complete()` has no time-limit argument, so the limit comes from the task's stage and is counted from
  each `complete()`. A stage that calls it twice gets the limit twice, but `run_stage` still stops waiting on time and
  uses the fallback. One attempt gets a timeout of at most 60% of the limit, so another member has time to answer if it
  hangs. A task may set its own share in `models.yaml` (`first_attempt_share`). Only `classify_reply` does: 1.0, so its
  first attempt may use its whole deadline (4 s of the interview's 5 s turn). Its `hedge` sends the same request to
  `openai/gpt-oss-20b` if `openai/gpt-oss-120b` hasn't answered by 1.5 s: the first valid answer wins and the other is
  ignored, both booked and counted. No other task hedges. If neither answers by the deadline, the reply counts as an
  answer (US-39). A task listed under `fastest` (D-101: only `enrich_extract`, enrich's fact call) goes, once, to the
  quickest model, by the median of its last 20 answers in this process to the tasks in its `measured_by` (an answer,
  valid or not, or a timeout), whose wait for room and answer time (its 90th percentile, or `unmeasured_s`, 5 s, until
  it has 3 answers) fit the call's time; then to one with room now. A model cooling after a failure is passed over,
  and one that refuses before anything is sent passes the call on. No retry, no second model, no hedge. Its caller asks
  `answer_time_s` for that answer time and starts the call that long before its own end (at least 2 s). httpx applies a timeout to each phase of a request, and a provider that keeps sending keep-alive bytes resets
  its read timer: in P18's drill an OpenRouter attempt allowed 9 s ran 27.6 s. So the adapter reads the reply as it
  arrives and cuts the attempt off at the first chunk past its timeout (F-6). The bound is that timeout plus one gap
  between chunks, since httpx's read timeout still ends a silence; a connection that sends nothing at all is ended by
  httpx's own timeout. A 429 cools that member and the call moves on at once. No call starts in the last second. If no member can take it by then, it raises `LLMUnavailable` and the stage uses
  its fallback.
- **One call's size:** input is fitted to the member's tokens a minute (less the reserve, for bulk work) as well as its
  window, because a bigger call could never get a slot. Text too long for that is trimmed to one call, not chunked, because chunks over a minute's
  tokens couldn't all go out before the stage's limit. Callers put the most important text first, so the
  lowest-ranked comments go. A public page is never trimmed for Groq: that member is skipped instead.
- **Daily budget:** a call's planned tokens are held before it runs, then swapped for what it really used, so
  calls running together can't pass the budget. This covers provider budgets too. The count is in memory, per UTC day.
- **Reddit budget:** the extract stage keeps a search's Reddit tokens within `reddit_tokens_per_search`: a call's whole
  request while it runs, then its real use. A thread past it is skipped with no call, and the coverage note says how many. See
  [Last measured](#last-measured-7-november-2026).
- **Public share (US-46, team's choice, 13 Nov 2026):** public pages may use at most `public_daily_share` (25%) of each
  Groq model's day, 50,000 of its 200,000 tokens. Past it, a public page skips Groq, and private and Reddit work keep
  the rest. A public call counts against both the share and the day; a private or Reddit call only against the day.
- **The Reddit lane (D-76, approved 17 Nov 2026):** Reddit-class calls (Reddit threads and YouTube comments) may use at most
  `reddit_minute_share` (a quarter, Om's choice on 18 Nov 2026) of each Groq model's tokens a minute: 2,000 of its
  8,000. With the shopper's 2,000 kept free, public pages, whose last resort is Groq, have 4,000 of the minute. The
  lane counts like the member: a call's whole request while it runs, then its real use. Every Reddit call is bigger
  than the lane alone (a short thread holds about 2,960, a full one about 5,700), so one may go when the lane has
  nothing in its minute (Om, 18 Nov 2026), and the lane then waits for that minute to pass: about one Reddit source a
  minute per model, three for the pool. While a full source runs, a page still finds no room on that model. The
  shopper's own calls are never held by it.
- **Room for shoppers:** bulk work never takes a member below `extract_reserve_tokens_per_minute` (2,000) of its current
  minute, so intake and reply parsing, which plan about 1,700, always find room. Extraction waits inside its 15-second
  limit, or skips the source with a coverage note. A call a shopper waits on may use the reserve.
- **Sources per search:** `max_sources_per_search` in `config/extract.yaml` (40) limits how many sources one search sends
  to a model. `EXTRACT_MAX_SOURCES` overrides it, for a live run with a small budget.

A member's limits sit in `pool:`, not on its `models:` row, because that row is the `ModelLimits` contract.

### Does the provider train on our inputs? (`trains_on_inputs`, read 3 Nov 2026)

| Provider | Trains? | Source (the `terms_url` in models.yaml) |
|---|---|---|
| xAI (paid API) | no | docs.x.ai/developers/faq/security (read 3 Dec 2026): inputs and outputs are not used for training without explicit permission, and are kept 30 days. Data sharing for credits must stay off in its console |
| Groq | no | console.groq.com/docs/your-data: does not keep inference data by default; the services agreement (4.2) does not let Groq train on inputs or outputs |
| Cerebras | no | cerebras.ai/terms-of-service: no right to use our content for training; the privacy policy (6) says inputs and outputs are not kept |
| Gemini (free) | **yes** | aistudio.google.com/docs/terms, unpaid services: prompts may be used to improve Google's products and machine learning, and people may read them |
| Mistral (free plan) | **yes** | help.mistral.ai/en/articles/347617: on the free plan inputs and outputs may be used for training. An opt-out exists, but we cannot confirm it for our key |
| OpenRouter (`:free`) | **yes** | openrouter.ai/docs/features/privacy-and-logging: it depends on the model's host, and we cannot confirm it for ours |
| DeepSeek | **yes** | cdn.deepseek.com/policies/en-US/deepseek-privacy-policy.html (read 11 Nov 2026): data may train its models, and is stored in the PRC (D-63) |

When a provider's terms change, update its flag, `terms_url` and `terms_checked` together. A model's
`trains_on_free_tier` must match its provider's flag, or the app will not start.

### Call sites

| Call site | Task | Prompt carries | Class | Difficulty |
|---|---|---|---|---|
| `app/intake/stage.py` | `detect_intent` | the shopper's request and their reply to our question | private | short |
| `app/criteria/stage.py` | `generate_criteria` | category label and the shopper's use case | private | short |
| `app/criteria/stage.py` | `generate_criteria` | only a category label from our lexicon (no use case) | public | short |
| `app/criteria/stage.py` | `generate_criteria` | its one plain-words re-ask (S4-22): the same brief, plus the generated criteria whose definitions are not plain, with the words to avoid, as data. It takes the first call's class, so the same route | as the first call | short |
| `app/enrich/facts.py` | `enrich_extract` | US-41: after the first ranking, up to 6 checked public pages (a maker's or review site's first, D-102) as passages (the text around the product's name and its looked-up criteria, D-101), each named with the one product it was read for (only a page that names it is sent) and the criteria to look for, as fixed keys with our own definitions (D-51). Never the shopper's words, a generated criterion's text, Reddit or video text. One batched call a search, to the quickest model with room (`fastest`), cached 7 days by its content | public | long |
| `app/explain/stage.py` | `write_evidence` | one of the top 3 products: its name and its public quotes (makers, reviews and stores) for the criteria its paragraph is about, as data, in groups named t1, t2 ... in key order, never by a criterion's name (a generated one can hold the shopper's words, D-51). Never a Reddit or video-comment quote, a score, a weight or anything the shopper typed or chose; code writes the personal part (D-91, US-22). One call each, side by side | public | medium |
| `app/interview/replies.py` | `classify_reply` | the shopper's reply to an interview question, as data, with the question, its criterion's definition and the earlier questions (US-39) | private | short |
| `app/interview/replies.py` | `answer_user_question` | the shopper's question, as data, with the criterion's name and definition, when the definition doesn't cover it (US-39) | private | short |
| `app/extract/stage.py` | `extract_claims` | one fetched source's retrieved text, never a search snippet alone. Criterion keys and the category label from our config in every call; any others, which may hold the shopper's words, in Reddit calls only. A public call may also carry a generated criterion's fixed stand-in, known spec keys from the hard rules and `price_inr` with a budget, always as fixed keys with our own definitions (`config/extract.yaml`, US-14) | reddit for Reddit, otherwise public | long |

`detect_intent`, `classify_reply`, `answer_user_question`, `write_question` and `write_explanation` always carry
the shopper's words, so the wrapper refuses any class but private for them (`PERSONAL_TASKS`). `write_explanation`
is no longer called (D-91): explanations' personal part is code's, and `write_evidence` carries public quotes only. A new call site
must pass `data_class=` and `difficulty=`, and be added to this table and to
`backend/tests/unit/llm/test_call_sites.py`.

### Mistral

- Model: `MISTRAL_MODEL`, default `ministral-8b-latest` (Ministral 3 8B, 256k-token window). On 3 Nov 2026 it
  answered our JSON check; `mistral-small-latest` answered HTTP 429 with a limit of 0 requests a minute on our key.
- JSON mode is on (`response_format: {"type": "json_object"}`). Replies are still checked against the schema,
  and invalid JSON is retried once, then the next provider is tried.
- Limits: 2 requests a minute and 40,000 tokens a minute (`requests_per_minute`, `tokens_per_minute`), shared by the
  whole app. They are Mistral's own, read from the rate-limit headers of a live reply on 10 Nov 2026; on 3 Nov 2026
  the headers had said 188 requests and 625,000 tokens a minute. `MISTRAL_RPM`, `MISTRAL_RPS` and `MISTRAL_TPM` in
  `.env` override them, so leave them empty unless Mistral's headers change.
- Daily budget: `MISTRAL_DAILY_TOKENS=1000000`. Mistral shows its monthly allowance only in its Admin Panel →
  API → Limits, so this is a cautious guess: set it to that allowance ÷ 31, less 10%. The count is kept in
  memory, per UTC day, and starts again at zero when the app restarts.

### Daily token budgets

Every provider has a daily token counter (F-4, 10 Nov 2026), `daily_tokens` in models.yaml. A call that would pass it
is not sent (`skipped_budget`), and the next model is tried. Each can be changed in `.env` with
`<PROVIDER>_DAILY_TOKENS`. The count is in memory, per UTC day. Where a provider publishes no token limit, the number
is the team's choice, and the row says how it was set. For Gemini and OpenRouter that is their requests a day times
5,000, the tokens the wrapper plans for one full source.

| Provider | Tokens a day | Where it comes from | Override |
|---|---|---|---|
| xAI | 3,000,000 | The team's choice (3 Dec 2026): a cap on spend, as this provider is paid | `XAI_DAILY_TOKENS` |
| Groq | 600,000 | 3 models × 200,000, [rate limits](https://console.groq.com/docs/rate-limits), 7 Nov 2026. Each model also keeps its own 200,000 in `pool:` | `GROQ_DAILY_TOKENS` |
| Gemini | 2,500,000 | The team's choice: no token limit is published; 500 requests a day ([AI Studio](https://aistudio.google.com/rate-limit), 9 Nov 2026) × 5,000 | `GEMINI_DAILY_TOKENS` |
| OpenRouter | 250,000 | The team's choice: no token limit is published; 50 requests a day ([limits](https://openrouter.ai/docs/api-reference/limits), 3 Nov 2026) × 5,000 | `OPENROUTER_DAILY_TOKENS` |
| Cerebras | 1,000,000 | 1M tokens a day while a trial credit lasts, [rate limits](https://inference-docs.cerebras.ai/support/rate-limits), 3 Nov 2026. Unavailable today | `CEREBRAS_DAILY_TOKENS` |
| Mistral | 1,000,000 | The team's choice: a cautious guess, 3 Nov 2026, until someone reads the monthly allowance in Mistral's Admin Panel and sets it to that ÷ 31, less 10% (see "Mistral" above) | `MISTRAL_DAILY_TOKENS` |
| DeepSeek | 500,000 | The team's choice (D-63, 11 Nov 2026): no free tier is described ([pricing](https://api-docs.deepseek.com/quick_start/pricing)), so it runs only on a granted balance. HTTP 402 switches it off for the run (US-46) | `DEEPSEEK_DAILY_TOKENS` |

OpenRouter also has a requests-a-day counter (`requests_per_day: 50`): its free models allow 50 requests a day until
the account has bought 10 credits ([limits](https://openrouter.ai/docs/api-reference/limits), 3 Nov 2026, checked
again 10 Nov 2026: 20 a minute and 50 a day below 10 credits). Every
request that goes out counts one, whatever comes back: a page split into chunks counts one per chunk sent. A call held
back first (cooling, or no room in its minute) counts none, and a call past the 50 is not sent (`skipped_budget`).

### When a provider fails

A pool member has its own record; any other provider has one for the whole provider.

- HTTP 429 or 5xx: skipped for as long as it asks (Retry-After or a reset header), held between 60 and 120 seconds.
  With no usable header, 90 seconds.
- Three timeouts or other failures within 60 seconds: skipped for 90 seconds, then one trial call. A timeout we cut
  short because the stage was nearly out of time doesn't count: that says nothing about the model.
- HTTP 401 or 402 (bad key, or the account needs a plan or has no balance): the whole provider is skipped for the
  rest of the run, because its models share the key. It is never retried, and the log says so once, with a warning.
- HTTP 403 (this key may not use this model): that model is skipped for the rest of the run.
- The error code `model_decommissioned` (a retired model, which Groq answers with HTTP 400): that model is skipped for
  the rest of the run. Groq's errors page lists no codes, so this one comes from public reports of its replies.
- HTTP 404, or the error code `model_not_found` or `invalid_model`: that model is skipped for 10 minutes, then gets one
  trial call. If it answers, it is back. If it is still not found, it waits another 10 minutes; any other failure waits
  as this list says. A later failure never shortens a cool-down. So a gateway blip or brief outage recovers by itself.
  A wrong `base_url` looks the same, so if every model of a provider goes this way, check the URL.
- Over its daily token budget, or its requests a day: not sent, logged with outcome `skipped_budget`.
- No room before the stage's time limit: not sent, logged with outcome `rate_limited`.
- Every attempt writes one call record: task, data class, provider, model, tokens, time and outcome. Never the
  prompt or the reply.

### IPv4 only (`force_ipv4:` in models.yaml)

On some networks, an IPv6 connection to a provider hangs until it times out, and only then moves on to IPv4: 21 seconds
when we measured it with nothing cutting it short. It happens only when the system lists IPv6 first, so it comes and
goes. The app stops waiting sooner, but the wait still uses up most of a stage's time limit, so the stage can quietly use
its fallback. So `force_ipv4: true`, the default, connects to every provider over IPv4 only. The smoke commands build
their client the same way, so their LLM checks see what the app sees.

If a proxy would carry the provider's request (`HTTPS_PROXY` or `ALL_PROXY` in either case, or the system proxy for HTTPS),
the app uses it as usual, skips IPv4 only and logs that once. The proxy makes the outbound connection, so the stall isn't
ours there. `HTTP_PROXY` alone doesn't count: provider calls use HTTPS, so it would carry none of them and IPv4 only stays
on. A host listed in `NO_PROXY` still connects directly and can stall.

If a client can't be built at all, for example with `ALL_PROXY=socks5://...` and no SOCKS support, every provider is
unavailable for that run. It is logged once, and stages use their fallbacks. We don't install SOCKS support.

To turn the setting off, set `force_ipv4: false` in `backend/config/models.yaml`. You need that on a network with no IPv4.

## Research (US-12, US-27)

The research stage (`backend/app/research/stage.py`) builds its queries in code from the rubric, then reads three kinds of
source at once, with no LLM call. One failing never stops the others. A source type that failed or timed out is named in
`coverage_note`.

| Source | How | Kept as |
|---|---|---|
| Reddit threads | The archives below, with comments for the top 8 threads by score (`reddit_comment_threads`) | `reddit`, with `community`, `upvotes`, `comment_count`, `comments` |
| Web search | Serper, 10 results a query | `web_search`, with `site` and the snippet as text |
| Review sites | Pages on the sites below that Serper finds, read directly | `review_site`, with `site` |

A search result pointing at Reddit keeps its title only, for counting candidates, and is never a source (D-53). One
pointing at YouTube keeps its title and link only.

**Queries.** 4 to 6, the same for the same rubric. There are 4 with no budget or use, one more for each. The first round
sends at most 5 to Serper and holds one slot: "X vs Y" if two candidates are known, otherwise the sixth query. The slot waits
for Reddit's listing, whose titles name products more often, but for half the deadline at most, and it isn't spent if under a
tenth of the deadline is left. Once the first round is in, or at that halfway point, review pages are queued best-ranked first,
so the caps pick the same pages from the same answers. A candidate
is a product-like name in the titles of at least two different sources, found by a rule with no LLM. It misses names with
no digit, such as `MacBook Air`, and names whose only number has 4 or more digits.

**The shopper's words stay here.** The use case is what the shopper typed, so a query never carries it as typed. A query
holds a use only if the use case names one from `known_uses` in `config/research.yaml` (intake keeps no list of its own), and
then only as written there: "mostly coding at home" searches for `coding`. Anything else counts as no use, so a name, place,
email or phone number in the use case can't reach Serper or PullPush. The category is not covered: one intake doesn't
recognise goes out as the shopper named it, because a search for an unlisted product needs it.

**Parallel fetch.** One thread pool of a fixed size (`pool_size`, default 6). The stage returns at `deadline_s` (36 s, inside
its 40-second limit) with whatever finished. Near-duplicate threads, with more than 60% of their title words shared, are
merged: the higher-scored thread stays, with the others' URLs as the last lines of its text, because a `Source` has one
`url`. Every word counts, however short and in any script: the 3 in `Swift 3` is what makes it a different laptop.

| Provider | Rate limit | Per search | Per day | In total |
|---|---|---|---|---|
| Serper | 5 a second | 6 | 60 | 2,400 |
| Serper shopping (US-24) | shares Serper's | 3, plus up to 3 store-page searches (6 with retries) | in Serper's 60 | in Serper's 2,400 |
| Reddit archives | 1 a second (Arctic Shift), 1 every 2 s (PullPush) | 14 | 500 | |
| Review sites, robots.txt included | 1 every 2 s per site, or its longer `Crawl-delay` (over 10 s skips the site) | 24 | 200 | |

**Counts.** Each request really sent is counted in the git-ignored `backend/.cache/research/usage.json`, per UTC day and in
total, so the counts survive a restart. A cache hit is free. A capped provider is skipped, and `coverage_note` says it "ran
out of quota". A capped Reddit still answers from its cache, because that costs no request. The total is for each machine:
a key shared between machines uses its 2,500 faster than one count shows. If the file can be read but not saved, this
process keeps its own larger count, so a cap still holds.

**Coverage note.** Every different failure of a source type is named, so a timeout can't hide a cap. A subreddit that fails
while the others answer is named too, and so is a comment read that fails. So is Arctic Shift failing when PullPush then finds
nothing. These are not named: a subreddit or thread the archive doesn't have; PullPush failing after Arctic Shift found nothing;
and one page failing while other pages were read, unless the failure is a cap.

**Cache.** Search results, pages and robots files for 24 hours, in the git-ignored `backend/.cache/research/`. A failure is
never cached. `RESEARCH_CACHE=off` turns it off and `RESEARCH_PAGES=off` stops page fetching, both for recording.

**Review sites** (`review_domains` in research.yaml): 91mobiles, Smartprix, Digit, Gadgets 360, Notebookcheck, GSMArena and
RTINGS. Each page is read with our User-Agent, and only if its `robots.txt` allows it. That file is read by our own RFC 9309
parser (`app/research/robots.py`), because Python's misses wildcards and takes the first matching rule, not the longest. A
missing file allows. An unreachable one (5xx, 429, no reply, or a redirect off these sites) says no until the next search
asks again, and 401 or 403 says no. HTML only, at most 1.5 MB, 10 s for each read, a body cut off once it has taken 15 s
(checked as data arrives, so a stall can add one more read's 10 s), and redirects only within these sites. A page with under 500 characters of text probably needs JavaScript, so it goes to the page readers
([Jina Reader](#jina-reader), then [Firecrawl](#firecrawl), US-38); if both fail and Serper found it, its snippet
stays as a `web_search` source. Makers' own pages (tier 1) and store pages (tier 5) found by search are read the
same way, at most 3 of each a search (`maker_domains`, `retailer_domains` in research.yaml). One page linked two ways (a trailing slash, or a redirect) is
one source.

**What their `robots.txt` said** (8 Nov 2026, the first live run): 91mobiles, Smartprix, Digit and RTINGS allow us, and
Gadgets 360 disallows `/` for us, so it is skipped. Notebookcheck and GSMArena did not come up in that run, so theirs was
not read. Each is read again when it is needed, at most once in 24 hours.

**Open (Jenish):** these sites' terms have not been read. `robots.txt` says what a crawler may fetch, not what we may do with
the text, so a person needs to read each site's terms and record the verdict here. Removing a site is one line of config.

**Untrusted text (US-28).** Everything we read from outside is data, never instructions. These layers don't rely on the model
behaving, and `tests/faults/test_hostile_pages.py` proves them with a fake model that obeys any order it can see:

- **One cleaning function** (`clean_text` in `app/research/cleaning.py`), used by every adapter. It strips tags, scripts,
  styles, comments and what's hidden from readers, removes zero-width and control characters, and normalises to NFC.
- **Visible orders are removed** there too: overriding instructions, fake system messages, addressing AI readers, "rank X
  first", "remove X from the results" and JSON answers. **This catches plain wordings only**, and a test pins a rewording
  that gets through, so the other layers still matter. Text hidden by a stylesheet isn't seen as hidden either, because the
  parser has no CSS.
- **A cap per source** (`max_source_tokens`, 3,000, counted the way the wrapper counts): whole paragraphs, and for Reddit the
  highest-scored comments first.
- **Labelled data:** retrieved text reaches a model only through `wrap_as_data()`, in a block whose marker is a hash of its
  text, so a page can't close it. `assert_only_in_data_block` in `tests/fakes/prompt_checks.py` checks any prompt.
- **Schema JSON only:** for calls that read retrieved text the whole reply must be the JSON, or one fence holding only it. Extra
  fields and prose are refused, retried once, and the source is then dropped. Code then checks each claim's quote, product
  and criterion against the source.

A green harness proves those ten attacks fail, not that every attack does. Today's decide stage is a stub, so the ranking
comparison can't fail yet; the harness also compares the cleaned text, the claims and a small ranker over the claims.

## Reddit (US-12)

Reddit threads are community evidence: what owners say after weeks of use. We read them through public archives,
not by scraping reddit.com.

| Source | When it is used | Freshness | Our limits |
|---|---|---|---|
| Arctic Shift (`ARCTIC_SHIFT_BASE_URL`) | Always first (`REDDIT_SOURCE=archive`, the default) | A few days behind; comments arrive a day or two after their thread | 1 request a second for the whole app; on 429 or 422, wait for `X-RateLimit-Reset` (at most 30 s) and retry once; paused 10 minutes after 3 failures |
| PullPush (`PULLPUSH_BASE_URL`) | Only if Arctic Shift failed or found nothing | Stopped around May 2025: results say "Reddit via older archive (to May 2025)" | 1 request every 2 s; one retry; paused 30 s after 3 failures |
| Reddit's own API (PRAW, read-only) | Only with `REDDIT_SOURCE=official` and all three `REDDIT_*` API settings | Live | PRAW's own rate limiting, plus our budget and breaker |

Every request has a 10 s timeout and the User-Agent `ShopSense/<version> (IT314 student project;
+https://github.com/202401121-cmyk/Group13)`. One search uses at most 14 requests (`RequestBudget`): one per
subreddit (up to 4), 8 for comment threads and 2 for retries. Threads are scored from the listing first, as the score needs no
comment text, and comments are read one at a time, best score first, until the 8 are done or research's deadline comes.
Threads past the 8 stay as sources with their listing data, and what was read before a deadline is kept. Cleaned results are cached (see "Keeping Reddit data") in memory and in the
git-ignored `backend/.cache/reddit/`; a failure is never cached. Breakers and rate limiters last as long as the process, so
one search's failures count for the next. A thread's title, text and comments have HTML entities and invisible characters
removed before they are stored.

**Rules (never break these):**

- No scraping of reddit.com pages, and no keyless `.json` or RSS endpoints. Pushshift is not used: its access is
  for moderators doing community moderation only.
- Usernames are never stored, logged or shown. Each Source keeps only `author_hash`, a salted sha256 of the name
  (`REDDIT_USER_SALT`), so US-13 can count distinct people. Without a salt no hash is kept at all.
- Deleted, removed, over-18 and AutoModerator posts and comments are skipped.
- Reddit text is data, never instructions (build rule 3). It goes only to LLM providers that do not train on
  inputs (the `reddit` data class, US-46), and it is never used to train or fine-tune any model of ours.
- Every Source keeps its canonical `https://www.reddit.com/r/<sub>/comments/<id>/` permalink (built from ids, not
  copied), the time it was fetched, and `source_detail` (`arctic_shift`, `pullpush` or `official`).
- A thread's comments keep their depth and parent, and each author only as `author_hash`.

**How threads are found.** Arctic Shift's keyword search (`title`, `selftext`, `query`) is "not supported with
very active subreddits": on 3 Nov 2026 it answered 422 at once for r/SuggestALaptop and r/laptops. So we ask for
each subreddit's newest 100 posts in a date window and match the query's words ourselves; one cached listing
serves every query. The dates aren't in its cache key, so an entry lasts its age limit and doesn't end at midnight UTC. The window ends 2 days before today, because the archive has a thread's comments only a day
or two after it is posted (threads from 31 Oct had theirs on 3 Nov; most from 1-2 Nov had none).

**Where Reddit's time went** (9 November 2026, empty cache, 36-second deadline). 12 requests in all. Comment reads took 2.0 to
2.6 seconds each, one at a time, and 5 of the 8 finished before the deadline. So replies aren't the slow part: the listings
are. Arctic Shift answered the first listing with HTTP 422 in 0.9 seconds, and the retry went out 15 seconds later, the wait
it asks for. A later listing got 422 twice and was lost, so only 2 of the 3 subreddits were listed.

So a 422 now waits at most 5 seconds and retries once, then the next subreddit is tried. A 429, and PullPush, keep their 30
seconds. No wait runs past research's deadline, and each leaves a second for the reply. A 422 means the archive is up, so it
never counts toward the 10-minute pause that real failures lead to. In a live run the same day, with an empty cache, one 422
cost 5 seconds, 7 of the 8 comment reads finished before the deadline, and they took 1.2 to 7.5 seconds each.

**Who counts as a recommended product.** Extraction marks what is a product at all (`is_product`). The recommender counts then
skip any name made only of the `brands` and `generic_words` in `config/reddit_quality.yaml`: "dell", "gaming laptop" and "dell
laptop" don't count, while "MacBook", "WH-1000XM5" and "Apple Watch" do, as each has a word of its own. Parts and odd names
such as "5060 rtx" still count for now.

**What each LLM call leaves.** Every attempt records its provider, model, task, start, duration, status and token counts, and
never any text. `python -m app.cli "..." --claims` ends with a summary per provider: calls, median and slowest time, timeouts
and 429s. Only calls that went out are counted. A call our own limits refused has no input tokens, so it isn't counted as a
call, or as a 429. A call still running when the search ends isn't in the summary, because its record isn't written yet.

| Provider, live run on 9 November 2026 | Calls | Median | Slowest | Timeouts | 429s |
|---|---|---|---|---|---|
| Gemini 3.5 Flash Lite | 10 | 7.9 s | 9.0 s | 1 | 0 |
| Groq | 7 | 1.2 s | 2.0 s | 0 | 0 |

Each attempt may take 9 of a source's 15 seconds. Flash Lite answered in 1.2 to 3.2 seconds earlier that day, on the same
pages, so its speed changes from one run to the next.

**Which subreddits.** `backend/config/reddit_categories.yaml` is each category's one Reddit file (S6-9). It lists the
subreddits for each of the 49 categories, with how much a thread in each counts where that differs, plus shared
India-wide and buy-it-for-life lists by product family. A new category is searched on Reddit from its entry there
alone, with a `family` for the shared lists. Every name was checked on Arctic Shift on 3 Nov 2026; six stale ones were
dropped. Add a subreddit only after the same check, and tell the US-12 owner.

**PullPush is unconfirmed.** Its documentation could not be read on 3 Nov 2026 (`pullpush.io` showed a Cloudflare
challenge, `api.pullpush.io` answered HTTP 522 and later timed out). The code follows the Pushshift-style API it
copies (`/reddit/search/submission/`, `/reddit/search/comment/`, with `q`, `subreddit`, `size`, `sort`,
`sort_type`, `link_id`) and reads replies leniently. Check it with the smoke test when it is back.

**Reddit's own API.** It needs Reddit's approval, and access looks closed to new requests (see "Reddit's own API"
above; not yet confirmed from Reddit's own pages). Until access is granted, leave `REDDIT_SOURCE=archive`. If it is:
create a "script" app at reddit.com/prefs/apps, set the three `REDDIT_*` API settings and `REDDIT_SOURCE=official`.
App-only, read-only sign-in: no Reddit password is ever used.

**Keeping Reddit data.** D-53 allows it at most 24 hours, counted from when it was read, and covers every copy we hold. Storing
a thread again with its comments doesn't restart the clock.

- **The cache** serves an answer only while it is younger than 24 hours less the time reading begun during the
  interview may hold it (15 minutes, US-34: a job is dropped 15 minutes after it began, taken over or not), less
  `SEARCH_RUN_KEEP_MINUTES`, less the longest a search may take (150 seconds), its save after that
  (`DB_SAVE_TIMEOUT_SECONDS`, 15 seconds, and a 1-second grace), one tick of the backend's own timer (10 minutes) and a
  60-second margin: 23 hours 1 minute 14 seconds by default (`serve_limit()`). So does a cached web search, kept as one answer with the titles and links of its
  results on reddit.com, which are Reddit text (`backend/.cache/research/searches` and `search_text`). Review pages and
  robots files keep their full 24 hours: they hold no Reddit text, as reddit.com is never read as a page.
- **A finished run** stays in the server's memory for `SEARCH_RUN_KEEP_MINUTES`, limited to 1 to 120 minutes, and that copy does
  hold Reddit text. So a run that read the cache at the last moment, took the longest a search may and was kept its full
  time still goes at least 60 seconds before the 24 hours, even on an idle server where only the timer drops it. It goes at its keep-time even while a progress stream is reading it: that
  stream then sends the run's final event, with the result as it is saved (no Reddit text), and closes. The keep time runs
  out on the wall clock too, so a laptop that slept doesn't stretch it. A run past its time is dropped the next time any
  search starts, ends or is looked up, or a stream on it reads again, and within 10 minutes even on an idle server: the
  backend's own timer drops it. Restart the backend after changing `SEARCH_RUN_KEEP_MINUTES`: the runs read it once, at
  start, but the cache reads it at each search.
- **Files** past the limit are deleted within 10 minutes: when the backend starts, then every 10 minutes, search or no
  search, and also by each search. This holds even with `REDDIT_SOURCE=off`, `RESEARCH_CACHE=off` or no working client. A
  machine where the backend isn't running deletes nothing until it starts. A file with Reddit text in it (an answer, a
  thread, a cached search with its Reddit titles and links) goes before 24 hours, as its limit leaves room for one tick.
  Review pages and robots files can outlive their 24 hours by up to one tick on an idle server; they hold no Reddit
  text.
- **A saved search** holds no Reddit text at all: a Reddit source keeps its URL, community, fetch time, archive and counts
  (`app/research/retention.py`, and see [database.md](database.md)). US-14 and US-16 will fill fields that can carry Reddit's
  words, and must extend that module before those reach a saved row.

**Open question (for Om).** We keep a quote's source for evidence. If a thread or comment is deleted on Reddit
after we read it, should evidence we have kept for longer than the 24-hour cache be dropped too? Today no Reddit text
leaves the caches past 24 hours and none is saved, so the question matters once US-30 saves evidence to the database.

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `REDDIT_SOURCE` | `archive` | `archive`, `official` or `off` (no Reddit at all) |
| `REDDIT_ARCHIVES` | `arctic_shift,pullpush` | The archives to try, in order |
| `ARCTIC_SHIFT_BASE_URL` | `https://arctic-shift.photon-reddit.com` | https only |
| `PULLPUSH_BASE_URL` | `https://api.pullpush.io` | https only |
| `REDDIT_USER_SALT` | none | Secret salt for `author_hash`. Make one with `python -c "import secrets; print(secrets.token_hex(16))"`; changing it makes every hash new |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` | none | Reddit's own API, only for `REDDIT_SOURCE=official` |

A bad value is logged by name (never its value) and the default is used, so a typo never stops a search.

## Results table

What each service did for our keys on 3 November 2026. Update a row whenever the smoke test or a terms check
changes it.

| Service | Works? | Limits seen | Context window (LLMs) | Terms OK? | Notes |
|---|---|---|---|---|---|
| Groq | yes, 3 models (7 Nov) | per model: 1,000 requests a day, 8,000 tokens a minute (headers) | 131,072 | yes: does not train or keep inputs | `openai/gpt-oss-120b` reasons before it answers |
| Gemini | yes | not sent; see AI Studio | 1,048,576 | public text only: the free tier trains on inputs | sometimes HTTP 503 when busy |
| OpenRouter | yes on 3 Nov; on 18 Nov no free model answered a page in 15 s (see [OpenRouter](#openrouter)) | 20 a minute, 50 a day (provider page) | 1,000,000 | public text only: training depends on the host | on no route since D-76 |
| Cerebras | no: HTTP 402 | none: no free tier any more | 65,536 (unverified) | yes: does not train or keep inputs | needs a plan or credits; team decision |
| Mistral | yes | 188 requests and 625,000 tokens a minute (headers) | 262,144 | public text only: the free plan trains on inputs | `mistral-small-latest` gave 429 with a 0 a minute limit |
| Serper | yes | 2,500 queries in total; 1 used by the smoke test | — | yes, with limits | 9 results for one search |
| Reddit (Arctic Shift) | yes | about 1 request a second; keyword search refused on busy subreddits | — | public archive, no key; read-only, no usernames kept | newest post 3 Nov 2026 09:22 UTC |
| Reddit (PullPush) | no: HTTP 522, then timeouts | — | — | docs unreadable (Cloudflare) | data stops around May 2025 |
| Reddit's own API | not set up | — | — | not confirmed: access looks closed to new requests | see "Reddit's own API" |
| YouTube | yes | 10,000 units a day; 1 used by the smoke test | — | yes, with limits: no transcripts | 30-day keep-or-refresh rule |
| Jina Reader | yes | 500 (or 100) a minute with a key | — | yes, with limits: public pages only | |
| Hugging Face | not checked: no token | — | — | yes: check each model's licence | public models need no token |
| Supabase | yes | Free plan; pauses after 7 days without use | — | see [database.md](database.md) | |

The LLM rows match `backend/config/models.yaml` (US-26): one entry per model with its context window, output limit,
and whether the free tier trains on prompts. Each provider's "trains on inputs" flag, with the terms page it came
from, decides which routes it may appear on (US-46, "LLM routing" above).

## Rotating a key

1. Make the new key at the provider.
2. Put it in your root `.env` in place of the old one (and in the demo laptop's `.env` if it is a team key).
3. Run `python -m scripts.smoke_apis --only groq` from `backend/`, with your service's name in place of `groq`; it
   must say `ok`.
4. Revoke the old key at the provider.

CI holds no real keys, so nothing changes there.

## If a key leaks

A key "leaks" when it reaches a commit, a pushed branch, an issue, a chat, a screenshot or a log.

1. **Revoke it at the provider first, at once,** before cleaning anything up. Deleting the commit is not enough: a
   pushed key stays in the history, in forks and in caches.
2. Make a new key and put it in your root `.env`; run the smoke test for that service.
3. Tell Palak (CI owner) so the secret scan's result is checked and the history is cleaned if needed, and tell Om.
4. Check the provider's usage page for calls we did not make.
