# Deploying ShopSense to staging (DEP-1)

Staging is a free copy of the app on the internet. It lets hosting problems surface now instead of at the demo (P-08).
It also shows two things: that a search never needs the database (build rule 10), and whether the matcher fits the
free backend's memory (P-10).

| Part | Where | Plan | Settings in the repository | Owner |
|---|---|---|---|---|
| Backend (FastAPI) | Render web service | Free | [`render.yaml`](../render.yaml) | Pal |
| Citation check (its model, S5-4c) | Render web service `shopsense-nli` | Free | [`render.yaml`](../render.yaml), [`nli_service/`](../nli_service/) | Pal |
| Frontend (TanStack Start) | Vercel project | Hobby | `frontend/vercel.json`, `frontend/vite.config.ts` | Yashkumar |
| Database | Supabase (the team's project) | Free | [database.md](database.md) | Om |

**Secrets live only in the Render and Vercel dashboards.** The repository holds the names of the variables, never
their values. Never paste a key into a file, an issue or a chat.

## 1. The free tiers (checked on 14 Nov 2026)

These shape how staging behaves. Check them again before the demo: free plans change.

**Render, free web services**
- [Free instances](https://render.com/docs/free):
  - a service spins down after **15 minutes without inbound traffic**;
  - the next request waits **about one minute** while it starts again;
  - there are **750 free instance hours** per workspace each calendar month;
  - there is no persistent disk, and the filesystem is ephemeral: files written while running are lost on every
    redeploy, restart or spin-down;
  - Render may restart a free service at any time.
- [Blueprint spec](https://render.com/docs/blueprint-spec): the `free` plan is **0.1 CPU and 512 MB**. A variable
  marked `sync: false` is asked for in the dashboard once, when the Blueprint is created; later Blueprint syncs
  ignore it.
- [Python version](https://render.com/docs/python-version): services created after 3 Nov 2026 default to **Python
  3.14.10**. That's why `render.yaml` sets `PYTHON_VERSION` to a full 3.11 version, the one CI tests.
- [Rollbacks](https://render.com/docs/rollbacks): a rollback reuses an earlier deploy's build, start command and
  environment variables. **A rollback from the dashboard turns automatic deploys off** until they are switched on again
  in Settings.

**Render, read again on 29 Nov 2026 for the citation service (S5-4c)** ([free](https://render.com/docs/free),
[Blueprint spec](https://render.com/docs/blueprint-spec), [monorepos](https://render.com/docs/monorepo-support),
[private network](https://render.com/docs/private-network); none of the pages shows a date of its own):
- the `free` plan is still **0.1 CPU and 512 MB**;
- a free web service still spins down after **15 minutes without inbound traffic** and takes **about one minute** to
  start again;
- the **750 free instance hours** are per workspace each month. The page counts them for the workspace, so the two
  free services share them; a service that has spun down uses none. When they run out, Render **suspends every free
  web service until the next month**;
- a free web service can *send* private network requests but **can't receive them**, so the backend reaches
  `shopsense-nli` at its public `https://…onrender.com` address;
- a service on a native runtime (Python) can read files outside its root folder, but only changes inside it deploy
  it again. That is why `nli_service/model.yaml` is a copy of the pin in `backend/config/nli.yaml`
  (`nli_service/tests/test_pinned.py` fails when they differ): a change to the pin then redeploys both;
- free services count against the workspace's monthly outbound bandwidth; the page doesn't give the amount. With no
  payment method, running out suspends the free services for the rest of the month.

**Vercel, Hobby plan**
- [Hobby plan](https://vercel.com/docs/plans/hobby) (page updated 12 Nov 2026):
  - it is free;
  - functions run for at most **300 seconds**;
  - each project gets **100 deployments a day**;
  - runtime logs are kept for 1 hour.
- Hobby is for personal, non-commercial use only. Vercel's [Terms of Service](https://vercel.com/legal/terms) and
  [fair use guidelines](https://vercel.com/docs/limits/fair-use-guidelines) count payments, ads, affiliate links and
  paid work as commercial. A student project with none of those fits.
- [TanStack Start on Vercel](https://vercel.com/docs/frameworks/full-stack/tanstack-start) (page updated 14 Nov
  2026): the app needs Nitro's Vite plugin. [Nitro's Vercel page](https://nitro.build/deploy/providers/vercel) names
  the preset `vercel`.
- [Root Directory](https://vercel.com/docs/builds/configure-a-build#root-directory): by default, a build can read
  files outside the project's folder. The frontend needs this, because its build reads `shared/contracts/`.
- [Instant Rollback](https://vercel.com/docs/instant-rollback): on Hobby, only to the previous production
  deployment. Afterwards, new pushes don't go live until the rollback is undone.
- Vercel's [deploy guide](https://vercel.com/kb/guide/deploy-a-tanstack-start-app-to-vercel) (updated 14 Oct 2026):
  - Vercel usually detects the framework, and `vercel.json` with `"framework": "tanstack-start"` makes it certain;
  - it asks for Node.js 24 or later;
  - a `VITE_` variable is bundled into the code the browser downloads, so it must never hold a secret.

**What this means for us**
- **The first request after 15 idle minutes takes about a minute.** The page's first call (the request) gives up
  after 12 seconds, so a sleeping backend makes the first search fail. **Before showing staging, open
  `/api/health` and wait for its answer.** The smoke check (section 5) times this.
- **Every spin-down empties the caches**, because the filesystem is ephemeral. That covers saved criteria, the
  research cache, the Reddit cache and the downloaded matcher model (91 MB). So the first search after a start is
  slower.
- **Every spin-down also resets the usage limits.** `backend/config/research.yaml` caps each provider per search, per
  day and in total, but it keeps those counts in `backend/.cache/research/usage.json`, and that file goes too. The
  LLM providers' daily token budgets are kept in memory, so a restart resets them as well.
  - On staging the limits therefore hold only between two spin-downs. The Serper total of 2,400 can't build up, and
    each start allows another day's worth: 60 Serper queries and 300 Firecrawl credits.
  - Searching needs no sign-in, so anyone with the address can start searches that spend the team's keys.
  - So:
    - give staging its own Serper key if you can;
    - leave `JINA_API_KEY` empty on staging (plain page reads still work). `FIRECRAWL_API_KEY` is now the team's
      student key (D-99, D-100 item 10), so the hosted demo reads hard pages through the reader ladder and finds stores'
      own pages. The caps protect its credits (below);
    - suspend the service from its Settings page when nobody is checking it;
    - share the address only within the team until login exists (D-65, US-30).
- **512 MB is shared by every search running at once**, so staging runs one search at a time (`SEARCH_RUN_WORKERS=1`).
  A second search gets the app's "busy, try again" answer.
- **Firecrawl is paced at 8 requests a minute and 2 at once** (S6-7, `firecrawl_limits` in
  `backend/config/research.yaml`), below the account's 10 a minute. The processes on one machine share that pace
  through `backend/.cache/research/firecrawl_pace.json`, so it holds on the service itself (and an empty disk after a
  spin-down simply starts a fresh minute). **The file is per machine only:** staging and a laptop using the same key
  don't see each other's requests, so during a demo only one of them searches (docs/drills.md). A 429 pauses
  Firecrawl for every stage on the machine, for its Retry-After or a backoff of at most 5 minutes.
- **Every search is saved** (D-36), and staging saves into the team's Supabase: **staging keeps `DATABASE_URL`**
  (D-65, 14 Nov 2026), so saving is proved on the real database. A stranger's search would save the request they
  typed, which is private data (D-51). So the address stays within the team until login (US-30), and every session
  the team's own checks create is listed in section 6 and deleted afterwards.

## 2. Backend on Render (Pal)

### Create the service
1. Make sure `render.yaml` is on `main` (merge this change first).
2. In the Render dashboard, choose **New > Blueprint** and connect the GitHub repository. Pick the `main` branch.
   Render reads `render.yaml` and shows one web service, `shopsense-backend-staging` (free, Singapore).
3. Render asks for each variable in the table below. Enter the staging values. A service that staging doesn't use can
   be left empty.
4. Create it. The first build installs the backend (`pip install -e .`, in `backend/`) and takes a few minutes.

`render.yaml` sets the rest:
- Python 3.11 (`PYTHON_VERSION`);
- the citation check through its own service (`NLI=remote`, see below and "The citation service");
- the start command, `uvicorn app.main:app --host 0.0.0.0 --port $PORT`;
- the health check, `/api/health`;
- automatic deploys of each commit on `main` whose CI checks pass (`checksPass`). Render deploys only when a commit
  changes something under `backend/` (the service's root folder); a docs or frontend change doesn't redeploy it.

### The variables
These are the variables `render.yaml` names. `backend/tests/unit/test_render_blueprint.py` checks that this table
and the file name the same ones.

<!-- render-variables -->
| Variable | Staging value | Secret? |
|---|---|---|
| `FRONTEND_ORIGINS` | The Vercel production address, such as `https://<project>.vercel.app`, with no slash at the end. Commas separate more than one. Never `*`. | no |
| `XAI_API_KEY` | The team's xAI (Grok) key, the paid provider tried first | **yes** |
| `GROQ_API_KEY` | The team's Groq key | **yes** |
| `GEMINI_API_KEY` | The team's Gemini key | **yes** |
| `OPENROUTER_API_KEY` | The team's OpenRouter key | **yes** |
| `CEREBRAS_API_KEY` | The team's Cerebras key | **yes** |
| `MISTRAL_API_KEY` | The team's Mistral key | **yes** |
| `DEEPSEEK_API_KEY` | The team's DeepSeek key, on its granted balance only: never add a payment method (D-11). Empty leaves DeepSeek out of the public fallback (US-46). | **yes** |
| `SERPER_API_KEY` | The team's Serper key | **yes** |
| `YOUTUBE_API_KEY` | The team's YouTube Data API key, restricted to that API. Empty leaves YouTube out of every search (US-38). | **yes** |
| `JINA_API_KEY` | Leave empty on staging (section 1). If set, the team's Jina key. | **yes** |
| `FIRECRAWL_API_KEY` | The team's student key (D-99, D-100 item 10): 10,000 credits in all. **How the caps protect them:** every request's credits are counted before it is sent. Each stage of a search (research, enrich, commerce) may spend at most 30 credits and 8 pages, and staging runs one search at a time. On staging, research.yaml's day (300) and total (9,000) restart with each spin-down, as its counts live on the service's own disk. So suspend the service when nobody is checking it. When the account's credits run out, Firecrawl answers 402, which switches it off for the run, and every page is read the other ways. | **yes** |
| `SAFE_BROWSING_API_KEY` | Optional (US-24, D-99): the team's Google Safe Browsing key, restricted to that API. Empty skips the check, said once in the log; store pages are still checked by code otherwise. | **yes** |
| `REDDIT_SOURCE` | `archive` | no |
| `REDDIT_USER_SALT` | A new random value for staging (`python -c "import secrets; print(secrets.token_hex(32))"`). Never the laptop's. | **yes** |
| `DATABASE_URL` | The Supabase **Session pooler** string, ending in `?sslmode=require` ([database.md](database.md)). The direct connection is IPv6 only. | **yes** |
| `DB_TIMEOUT_SECONDS` | `2` | no |
| `DB_SAVE_TIMEOUT_SECONDS` | `15`, or leave it unset (the same). A finished search's save only, 2 to 15 seconds (a higher value is refused and 15 is used, so the frontend's 170-second wait covers it), after the search's 150 (P-38): on 20 Nov a signed-in search's save timed out at 2 s from a slow network while every other call worked. | no |
| `SUPABASE_URL` | The project's address, `https://<project-ref>.supabase.co`, with no slash at the end. The backend checks sign-ins against this project's public signing keys (US-30). Empty turns sign-in off: every caller is a guest. | no |
| `SUPABASE_SECRET_KEY` | A Supabase secret key (`sb_secret_...`, Supabase > Project Settings > API keys), for one thing: deleting a shopper's account (US-11, [api-setup.md](api-setup.md#supabase-auth-deleting-an-account-us-11-p-43)). Backend only, never the browser (D-32). Empty: `DELETE /api/me` answers 503 and everything else works. | **yes** |
| `MATCHER` | `model` (see below) | no |
| `MEMORY` | `on`, the default: a signed-in shopper's preferences are remembered (US-06). `off` switches memory off, and the interview runs as before. | no |
| `RESULT_CACHE` | `on`, the default: an exact repeat of a search (the same request, category and priorities, and a signed-in shopper's stored preferences) answers from `backend/.cache/results/` until its Reddit limit, without Reddit text (US-34). The disk is wiped at each spin-down, so the cache starts empty. `off` runs every search. | no |
| `NLI` | Set by `render.yaml` (`remote`, see below). Nothing to enter. `remote`: each evidence sentence of an explanation is checked against the quotes it cites by `shopsense-nli`. Without `NLI_URL` and `NLI_SECRET`, or with the service down or slower than 2 s, a sentence stays only when it quotes its evidence word for word, as with `off`. | no |
| `NLI_URL` | `shopsense-nli`'s address, such as `https://<nli-service>.onrender.com`, with no slash at the end (see "The citation service"). It must be `https`. Empty: the citation check is off, as before S5-4c. | no |
| `NLI_SECRET` | The same long random value as `shopsense-nli`'s `NLI_SECRET` (see "The citation service"). At least 32 characters; shorter or empty switches the check off. | **yes** |
| `EXTRACT_MAX_SOURCES` | `5` | no |
| `SEARCH_RUN_WORKERS` | `1` | no |
| `TRUSTED_PROXIES` | `10.0.0.0/8,172.16.0.0/12,192.168.0.0/16`: Render's private network, where its proxy reaches the service from (see below). Left empty on Render, the backend uses these same ranges and says so in the log at start-up. Never `0.0.0.0/0`. | no |
| `PYTHON_VERSION` | Set by `render.yaml` (`3.11.15`). Nothing to enter. | no |
<!-- render-variables -->

**Why these values**
- **`MATCHER=model`.** DEP-1 tries the trained matcher on staging when it fits the memory (P-10), though the app's own
  default stays fuzzy (ml/MODELS.md, card 1). S3-15 measured a whole search at 254 MB peak with the matcher loaded, and
  86 MB without it. That fits 512 MB.
  - With 0.1 CPU the model will often run past its 3-second share of the match stage. That search matches with fuzzy
    matching instead and logs `match: fuzzy matching ran instead of the model: …`.
  - A single batch of pairs can even outlast the stage's 5-second limit. The runner then logs
    `stage match: TimeoutError; using its fallback`, the fallback still matches with fuzzy matching, and the results
    say a simpler fallback was used.
  - If Render's memory graph comes near 512 MB, or the timeouts show up often, set `MATCHER=fuzzy`.
- **`NLI=remote`, written in `render.yaml`.** The citation check's model doesn't fit 512 MB beside the app (P-10).
  S5-4 measured it on 21 Nov 2026, and S5-4b again: with the matcher and this model loaded, the process held 511 MB,
  and 550 MB after checking (`backend/evals/results/citation.json`). So staging never loads it: the value is in the
  file, not typed in the dashboard, and the backend asks `shopsense-nli`, which runs the same pinned model at full
  quality (D-93, P-49). With `NLI_URL` unset, staging behaves as before S5-4c: an evidence sentence stays only when
  it quotes its evidence word for word; code's sentences always appear (D-91).
- **`EXTRACT_MAX_SOURCES=5`.** A search reads at most 5 sources: shorter on 0.1 CPU, with fewer model calls.
- **`SEARCH_RUN_WORKERS=1`.** One search at a time on 512 MB.
- **`TRUSTED_PROXIES`, for the rate limits (US-47, D-110).** Each guest may start 10 searches a minute, counted by
  their network address (an IPv6 guest by their /64), and the API answers at most 200 requests a minute in all
  (`backend/config/rate_limits.yaml`). On Render the socket's address is always Render's proxy, which passes the
  shopper's address in `X-Forwarded-For`. Anyone can send that header, so the backend reads it only when the socket's
  address is in `TRUSTED_PROXIES`; from anywhere else it is ignored, and the socket's own address is used. Render
  doesn't publish its proxy's addresses, but nothing outside Render reaches the service except through that proxy,
  over Render's private network; so the private ranges above can only be Render's proxy, or another of our own
  services, which never sends the header. **Left empty on Render** (where Render sets `RENDER`), the backend trusts
  these same private ranges and logs `TRUSTED_PROXIES is not set: on Render, ...` at start-up; anywhere else, empty
  trusts nothing. Don't set uvicorn's `--proxy-headers` or `FORWARDED_ALLOW_IPS`: the app reads the header itself.
  - **Which entry is the shopper, and why (a deviation, pending agreement).** DECIDED 1 says "the first address in
    Render's forwarding header". Reports on Render's community forum say its proxy adds to an `X-Forwarded-For` the
    browser sent instead of replacing it. If so, the first entry is whatever the browser wrote: a guest could get more
    than 10 searches a minute by writing a new one each time, or lock another shopper out by writing theirs. So the
    backend reads the header from the right, past every address inside `TRUSTED_PROXIES`, and the first address that
    isn't a trusted proxy is the shopper: the one Render's proxy itself saw. Where Render replaces the header, this is
    the same address as the first. **Vaishvi, Pal and Om to agree** this reading in place of DECIDED 1's wording.
  - **The one-time check on staging.** Once per process, the first search start that carries the header logs its
    shape, never an address, as a warning: `rate limits, one-time check: the socket is trusted; X-Forwarded-For has 1
    entry: public`. After a deploy, start one search as a guest and read that line in Render's log. Expected: the
    socket is `trusted`, and the entry just left of any `trusted` ones is `public`. If the socket is `public` or
    `private`, `TRUSTED_PROXIES` doesn't cover Render's proxy: every guest shares one count until it does, so ask
    Render support for the range. More `public` entries further left are what a browser or another proxy wrote; they
    are never used.
  - **Then check two guests:** start searches from two different networks (a phone on mobile data and a laptop on
    Wi-Fi). Each must get its own 10. The overall 200 requests a minute still holds for everyone, and a signed-in
    shopper is always counted by their account.
- **`DATABASE_URL` is set** so saving can be proved. A search still finishes without it: the health check then says
  `"database": "off"` (unset) or `"down"` (unreachable), and nothing else changes.

### The citation service (`shopsense-nli`, S5-4c)
`render.yaml` describes a second free web service, `shopsense-nli` in Singapore, beside the backend. It runs
`nli_service/`: the citation check's model and nothing else (D-93, P-49). It keeps no text and logs none (D-91).
- **What it does:** `POST /check` takes at most 16 pairs (a cited public quote and an evidence sentence, each at most
  2,000 characters) and gives the model's three probabilities for each. `GET /health` answers at once and says
  whether the model is ready, with the process's memory.
- **Who may call it:** only a request with the header `X-NLI-Secret` equal to its `NLI_SECRET` (compared in constant
  time); any other gets 401. It is on the public internet, because a free service can't receive private traffic.
- **The model** is downloaded once in the build (`python model.py`), from Hugging Face at the pinned revision, with
  both sha256 checked, so a cold start doesn't fetch 145 MB again.
- **Waking it:** each search sends one `GET /health` as it starts, without waiting for it. A search takes far longer
  than the service's minute to start, so the service is awake by the time explanations are checked. A check that
  finds it still asleep, down, or slower than 2 s falls back for that search, with one log line.

**Create it (Pal):**
1. Make a secret on your laptop, and keep it only in the two dashboards:
   `python -c "import secrets; print(secrets.token_hex(32))"`. Never paste it into a file, an issue or a chat.
2. In the Render dashboard, open the Blueprint and choose **Sync** (or create it from `main`, as above). Render shows
   `shopsense-nli` as a new service and asks for its `NLI_SECRET`: paste the secret.
3. When its first deploy is live, copy its address (`https://<nli-service>.onrender.com`).
4. On `shopsense-backend-staging`, set `NLI_URL` to that address and `NLI_SECRET` to the same secret, then **Save,
   rebuild, and deploy**.
5. Check it:
   ```bash
   curl -s https://<nli-service>.onrender.com/health
   # {"status":"ok","model":"ready","peak_mb":…,"now_mb":…}   ("loading" for a minute after a start)
   curl -s -o /dev/null -w "%{http_code}\n" -X POST https://<nli-service>.onrender.com/check \
     -H "content-type: application/json" -d '{"pairs":[{"premise":"a","hypothesis":"b"}]}'
   # 401: without the secret, nothing is checked
   ```
   Then run one search on staging: its explanations' evidence sentences say they were checked, and Render's backend
   log has no `explain: the citation check fell back` line.
6. **Hours:** both services draw on the workspace's 750 free hours. Suspend both when nobody is checking staging.

<!-- render-nli-variables -->
| Variable | Value | Secret? |
|---|---|---|
| `NLI_SECRET` | The secret from step 1, the same as the backend's `NLI_SECRET`. Empty or shorter than 32 characters: every `/check` is refused, and the backend falls back. | **yes** |
| `PYTHON_VERSION` | Set by `render.yaml` (`3.11.15`). Nothing to enter. | no |
<!-- render-nli-variables -->

**Measured on 29 Nov 2026** (`backend/evals/results/citation-service.json`, `python -m evals.citation.service` on a
laptop):
- **Memory:** the service peaked at **420.2 MB** on the batches the backend sends (five of 16 pairs, the longest
  the recorded runs give, and one search), and 410.4 MB once loaded: under the 450 MB line, inside 512 MB. The worst
  it accepts, 16 pairs of 2,000 characters a side, peaked at **440.3 to 442.7 MB** in four fresh starts in a row
  (and 440.7 to 443.4 MB in four earlier ones). At 64 pairs one run in four reached 452 MB, so a call carries at most
  16 pairs and the backend sends batches of 16. To stay there the service runs the model on one thread and scores the
  pairs in groups of at most 512 tokens (`nli_service/model.py`).
- **Time:** a 16-pair batch took 0.94 to 0.97 s on one laptop core, with the same probabilities as the model in the
  backend's own process; the worst 16 pairs took 25 to 32 s. A real search's batches are small: one per product, 1 to 3 pairs in the recorded runs. The
  largest took 0.14 s on one core, so roughly 1.4 s at Render's tenth of a CPU: inside the 2 s each call may take,
  but not by much.
- **One search through the service** (a recorded run replayed, with the real explain stage): explain finished OK,
  the service checked the top product's evidence sentences, and it kept the same sentences as the model in process.
- **If staging's log shows** `explain: the citation check fell back … took longer than 2 s` on most searches, the free
  host is too slow for the check: tell Rushiraj (P-49).

### Deploy
- **After creation,** each commit on `main` that changes `backend/` deploys by itself once its CI checks pass.
- **To deploy by hand,** open the service and choose **Manual Deploy > Deploy latest commit**.
- **A changed variable** takes effect after a deploy: save it with **Save, rebuild, and deploy**.

### Check it
```bash
curl -s https://<service>.onrender.com/api/health
# {"status":"ok","schema_version":"…","database":"ok"}
```
- **`"database": "off"`** means `DATABASE_URL` is empty.
- **`"down"`** means the database can't be reached: check that the string is the Session pooler one, with
  `sslmode=require`.

To check CORS for the Vercel address (you should see `access-control-allow-origin` with that address):
```bash
curl -s -o /dev/null -D - -X OPTIONS https://<service>.onrender.com/api/presearch/intake \
  -H "Origin: https://<project>.vercel.app" -H "Access-Control-Request-Method: POST"
```

### Roll back
1. Open the service's **Deploys** page, find the last good deploy and choose **Rollback**.
2. Turn **automatic deploys** back on in **Settings**: a rollback from the dashboard turns them off.
3. Fix the problem on `main` with a pull request. Reverting the bad commit is the quickest fix.

## 3. Frontend on Vercel (Yashkumar)

### What the repository sets
- **`frontend/vite.config.ts`** builds with Nitro. Nitro's preset comes from `frontend/src/lib/deploy/nitro-preset.ts`:
  - **`NITRO_PRESET`**, when set, wins;
  - else **`vercel`** when `VERCEL` is set, giving Vercel functions in `.vercel/output`;
  - else **`node-server`**, giving the plain Node server that `npm start` runs (the laptop demo).
- **`frontend/vercel.json`**:
  - names the framework (`tanstack-start`), so detection can't go wrong in our monorepo;
  - installs with `npm ci` from the lockfile, as CI does (`frontend/.npmrc` keeps `legacy-peer-deps`);
  - builds with `NITRO_PRESET=vercel npm run build`, so the Vercel build never depends on Vercel's system variables
    (step 6 below turns them off).

### Create the project
1. Make sure the change is on `main`.
2. In Vercel, choose **Add New > Project** and import the GitHub repository.
3. Set **Root Directory** to `frontend`. Keep **Include files outside the root directory in the Build Step** on (the
   default): the build reads `shared/contracts/` and `scripts/gen-frontend-types.sh`, outside `frontend/`.
4. The framework shows as **TanStack Start**. Leave the build command, output directory and install command as they
   are: `vercel.json` and the framework set them.
5. **Node.js version: nothing to set.** `frontend/package.json`'s `"engines": {"node": "24.x"}` overrides the
   project setting ([Node.js versions](https://vercel.com/docs/functions/runtimes/node-js/node-js-versions)), so
   Vercel builds on Node 24, the same as CI and every member (P-09, D-65). That meets the TanStack Start guide's "24 or
   later", and Vercel no longer moves to a newer major on its own. A change of Node version is a change to `engines`,
   CI's `node-version`, `scripts/doctor.py`'s `NODE_MAJOR` and `docs/setup.md` together; a test
   (`backend/tests/unit/stack/test_doctor.py`) checks the first three agree.
6. **Turn off Vercel's system variables:** Settings > Environment Variables, untick **Enable access to System
   Environment Variables**. This is a second guard.
   - With it on, Vercel adds `VITE_`-prefixed copies such as `VITE_VERCEL_GIT_COMMIT_AUTHOR_NAME` and
     `VITE_VERCEL_GIT_COMMIT_MESSAGE` to the build
     ([framework variables](https://vercel.com/docs/environment-variables/framework-environment-variables)).
   - The first guard is in the code (S4-19): the frontend reads only the allow-listed keys, each by its name, in one
     place, `frontend/src/lib/config.ts` (`PUBLIC_ENV_KEYS` and `publicEnv()`). A build copies into the browser only
     the values the code reads by name, so other `VITE_` variables stay out of every visitor's JavaScript even if one
     is set. Keep the setting off anyway, in case a later change reads the env whole.
7. Add the variables below, then deploy.

### The variables
| Variable | Production | Preview | Secret? |
|---|---|---|---|
| `VITE_API_MODE` | `live` | `mock` | no |
| `VITE_API_BASE_URL` | The Render address, such as `https://<service>.onrender.com`, with no slash at the end | not needed | no |

- **Only public values, and only these two.** A `VITE_` variable the code reads is copied into the JavaScript every
  visitor downloads, so it must never hold a key. The frontend reads only the keys in `PUBLIC_ENV_KEYS`
  (`frontend/src/lib/config.ts`): these two. A new public key is added there and to this table, never read anywhere
  else. Add no other `VITE_` variable on the project, and keep step 6's setting off.
  - `frontend/src/lib/deploy/deploy-config.test.ts` checks that the source names exactly these keys and never
    reads the env whole.
  - `vite-env-build.test.ts` builds the app with a decoy `VITE_` variable set, and checks that it stays out of the
    build.
- **Previews run in mock mode.** Each preview deployment has its own address, which is not in `FRONTEND_ORIGINS`, so
  the backend would refuse its calls. Mock mode shows the sample data and calls nothing.
- **A changed variable needs a redeploy:** the values are built into the code. **Deployments > … > Redeploy** does it.

### Deploy
Each push to `main` deploys production at once, without waiting for CI (section 4 says what follows), and each pull
request gets a preview. To deploy by hand, choose **Deployments > … > Redeploy** on the latest deployment.

### Check it
1. Open the production address. The home page loads.
2. Open the browser's developer tools (Network). A request goes to the Render address (`/api/presearch/intake`) and
   answers 200, with no CORS error in the Console.
3. If the Console shows a CORS error, `FRONTEND_ORIGINS` on Render doesn't hold this exact address (section 2).

### Roll back
[Instant Rollback](https://vercel.com/docs/instant-rollback) serves an earlier build at once, with no new build. On
Hobby it goes back to the **previous** production deployment only.
1. On the project's overview page, choose **Instant Rollback** on the production deployment tile, check the dialog and
   confirm.
2. Fix the problem on `main` with a pull request.
3. **Undo the rollback.** After a rollback, Vercel stops putting new pushes to `main` live. Choose **Manage** on the
   production tile and promote the fixed deployment.

### Build it locally the way Vercel does
From `frontend/`, `NITRO_PRESET=vercel npm run build` writes `.vercel/output/`, which is git-ignored and not linted.
`npm run build` alone still writes `.output/` for `npm start`.

## 4. Connect the two
1. Once Vercel has given the frontend its production address, set `FRONTEND_ORIGINS` on Render to it and deploy.
2. Set `VITE_API_BASE_URL` on Vercel to the Render address and redeploy (section 3).

Preview deployments get their own addresses, which are not in `FRONTEND_ORIGINS`. That is why previews run in mock
mode.

**The two halves deploy on different signals.** Vercel puts a push to `main` live at once. Render waits until the
commit's CI checks pass, and deploys only commits that change `backend/`. Two things follow:
- **After a contract change,** for the few minutes CI takes, the new frontend talks to the old backend, and live
  answers can fail the frontend's contract check.
- **A commit whose CI fails** still reaches Vercel, but never Render. Roll the frontend back (section 3) until `main`
  is green again.

## 5. Smoke check (DECIDED 5)
Run after both parts are deployed. The budget is D-65's (14 Nov 2026), for one search with **Reddit on**
(`REDDIT_SOURCE=archive`): 12 LLM calls, 6 Serper, 14 Reddit archive, 4 Jina and 2 Firecrawl.
- `research.yaml` caps a search at 6 Serper queries and 14 Reddit archive requests (4 listings, 8 comment reads, 2
  retries).
- `EXTRACT_MAX_SOURCES=5` keeps the LLM calls near 10.
- Jina is empty on staging (section 1), so it uses nothing. Firecrawl now has the team's student key (D-100 item 10),
  so a search may spend some of its credits, inside the caps (section 1).

The steps:
1. **Health, timed:** `curl -s -w "\n%{time_total} s\n" https://<service>.onrender.com/api/health` should show
   `"database": "ok"`.
2. **CORS:** the preflight in section 2, twice.
   - From the Vercel address, the answer is 200 and names that address in `access-control-allow-origin`.
   - From any other origin (a made-up `https://not-shopsense.example`), it is refused (400) and names no origin.
3. **One live search** from the deployed page, from the request through the interview to the results. Note:
   - the session ID (`sess_…`) and when it ran;
   - whether results came back and were saved;
   - which matcher ran, from Render's logs:
     - **the model:** no match line;
     - **fuzzy, past the share:** `match: fuzzy matching ran instead of the model: …`;
     - **fuzzy, past the stage's limit:** `stage match: TimeoutError; using its fallback`.
4. **Memory:** Render's free plan doesn't show memory (Application Metrics are for paid plans; only the 512 MB limit
   is shown). Instead, check the service's **Events** and **Logs** for that search's minutes: no "out of memory"
   restart or crash should appear.
5. **A first request after a spin-down:** after 15 or more idle minutes, time the health call again.

**The record.** Run on 18 Nov 2026 (19 Nov in India) against Pal's Render service and Yashkumar's Vercel project.
The repository is public, so their addresses are not written here (D-65): `<service>` and `<project>` stand for
them. Times are UTC.

| Date | Check | Result |
|---|---|---|
| 18 Nov 2026, 18:36 | Health, the first call after the service had been idle | HTTP 200 in **28.8 s**, `"database": "ok"`, schema 1.9.0. Most likely the service starting again; how long it had been idle wasn't measured. |
| 18 Nov 2026, 18:37 | Health, warm | HTTP 200 in 0.53 s |
| 18 Nov 2026, 18:37 | CORS from the Vercel address | Preflight 200, `access-control-allow-origin: https://<project>.vercel.app`. A GET carries the same header. |
| 18 Nov 2026, 18:37 | CORS from another origin | Preflight **400**, no `access-control-allow-origin`. A plain GET still answers 200, but with no allow header, so a browser on that origin can't read it. |
| 18 Nov 2026, 18:37–18:39 | The live search's request, criteria and interview, from the deployed page | A made-up request ("wireless earbuds for the gym under 3000 rupees"). <ul><li>**Intake:** the keyword rules (`detected_by: rules`): the page said "Our backup reader filled this in".</li><li>**Criteria:** generated, 10 of them.</li><li>**Interview:** 10 answers.</li><li>**The request:** saved (`request_saved: saved`).</li></ul> |
| 18 Nov 2026, 18:39:14–18:39:56 | The live search (`srch_a53470eeb7c65908a51da418`) | Finished in **41.7 s**, not partial, **saved** (`saved: true`). <ul><li>**Stages:**<ul><li>research OK (24.2 s, 54 sources: 20 Reddit, 20 search snippets, 6 review sites, 5 YouTube, 3 stores);</li><li>extract reported a time-out (16.6 s): at least 2 sources ran out of time and used the fallback;</li><li>match, verify, enrich, decide and explain OK;</li><li>commerce skipped (nothing ranked).</li></ul></li><li>**`llm_unavailable: true`:** no source sent to the AI services got an answer: each failed on every provider or ran out of time. So no claim was read and nothing was ranked. The page showed "We couldn't reach the AI services that read the sources" and the coverage note.</li><li>**Pending from Pal:** Render's logs for 18:37–18:40, to show why intake fell back and why the extraction calls failed, and whether the matcher model loaded. If there is no `match: fuzzy matching ran instead of the model` line, it loaded.</li></ul> |
| 18 Nov 2026, 18:37–18:40 | Calls used against the budget | Not countable: staging's counts and the providers' calls are not visible from outside. <ul><li>**Serper and Reddit:** bounded by `research.yaml`'s per-search caps, 6 and 14, the budget's numbers.</li><li>**LLM:** unknown. A failed read may try several providers, so the 12 can't be confirmed.</li><li>**Jina and Firecrawl:** use nothing if their keys are empty on the service, as section 1 asks; not checked from here.</li></ul> |
| 18 Nov 2026, 18:36–18:42 | Memory | Not measurable on the free plan (only the 512 MB limit is shown). Whether Events or Logs show an out-of-memory restart in these minutes: pending from Pal. The search finished, which a restart during it would have stopped. Match had no names to score (it took 0 ms), so this search tested at most the matcher model loading, not its scoring on 0.1 CPU (P-10). |
| 18 Nov 2026, 19:12 | Health after 31 minutes without our calls | HTTP 200 in 0.59 s: the service had not spun down. The first call above (28.8 s) is the start-up time we saw. |

## 6. Staging data to delete
Every session the team's own checks save on staging is listed here, so Om can delete it from Supabase.

Staging can't list the searches of anyone else who has the address: those are saved too, with the request they typed.
**D-65 (14 Nov 2026) settled this:**
- staging keeps the team's database (`DATABASE_URL`);
- the address stays within the team until login (US-30);
- the sessions the team's own checks create are listed here and deleted afterwards.

| Session ID | Created | What it holds | Deleted |
|---|---|---|---|
| `sess_fe23922a88fbcae0d852262d` | 18 Nov 2026, 18:37 UTC (the smoke check, section 5) | One request (18:37) and one search, `srch_a53470eeb7c65908a51da418` (18:39); no user linked | 18 Nov 2026, by Om, after listing them read-only. None are left for this session. |

**Not yet accounted for:** 11 requests and 5 searches created since 17 Nov 2026, 18:06 UTC (23:36 IST), that no
hand-over lists. They are probably the team's own searches, on staging or from a laptop. Rows are deleted only by exact
session ID, so they stay until their owners are known: anyone who wants theirs deleted sends Om the session IDs.
