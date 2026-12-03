<div align="center">

# ShopSense

### Tell it what you need in plain words. Get a ranked shortlist with a source behind every claim.

[![CI](https://github.com/202401121-cmyk/Group13/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/202401121-cmyk/Group13/actions/workflows/ci.yml)
![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-149ECA?logo=react&logoColor=white)
![TypeScript strict](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)
![Tests 14,000+](https://img.shields.io/badge/tests-14%2C000%2B-2ea44f)
![Backend coverage 100%](https://img.shields.io/badge/backend%20coverage-100%25-2ea44f)
![Core mutation score 97.9%](https://img.shields.io/badge/core%20mutation%20score-97.9%25-2ea44f)

[**What it does**](#what-it-does) · [**Screens**](#a-search-screen-by-screen) · [**How it works**](#how-a-search-works) ·
[**Architecture**](#architecture) · [**Quality**](#engineering-quality) · [**Quick start**](#quick-start) ·
[**Status**](#where-the-project-stands) · [**Team**](#team)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.jpg">
  <img src="docs/images/hero-light.jpg" alt="The ShopSense home page: find the right product, with evidence" width="900">
</picture>

<sub>IT314 Software Engineering · Group 13 · 10 students · six sprints</sub>

</div>

---

## What it does

Choosing a laptop or a phone means jumping between review sites, Reddit threads, videos and store pages that
disagree with each other. ShopSense does that reading for you.

> **"A laptop for coding under ₹70,000, at least 16 GB RAM, no gaming brands."**

1. It reads your request and picks the criteria that matter for that product.
2. It asks a few short questions, one at a time, and stops once your priorities are clear.
3. It researches web pages, Reddit and YouTube while you watch each step.
4. It ranks the products with plain code, says how sure it is, and explains why.
5. Every value opens to the **exact quote**, its **link** and **when it was read**.

## Why it is different

<table>
<tr>
<td width="33%" valign="top">

### 🔗 Every claim has a receipt

Each fact keeps its link, its exact words and the time it was read. A product no source mentions is never shown.

</td>
<td width="33%" valign="top">

### 🧮 Code decides, not the AI

A large language model (LLM) reads and writes text. Plain Python filters, scores and ranks, so the same facts give the
same order.

</td>
<td width="33%" valign="top">

### 🎲 Honest confidence

The ranking is simulated 1,000 times. It says each product's chance of being first, and "too close to call" when two are.

</td>
</tr>
<tr>
<td valign="top">

### 🚧 Must-haves are never broken

Over budget or against your rules? The product is held back, with the reason in plain words.

</td>
<td valign="top">

### 🔒 Your words stay private

What you type goes only to AI services that do not train on it. A test proves this for every AI task.

</td>
<td valign="top">

### 🛟 It does not fall over

Every stage has a time limit and a fallback. When a service fails, the search goes on and says what is missing.

</td>
</tr>
</table>

Unknown is never treated as bad: a missing value is looked up, or estimated from similar products and labelled
**estimated**. When sources disagree, you see **both values, each with its source**.

## A search, screen by screen

Screens from the app in mock mode, with built-in sample data (no real products, people or prices).

<table>
<tr>
<td width="50%"><img src="docs/images/request-light.jpg" alt="The request box with a plain-English shopping request"></td>
<td width="50%"><img src="docs/images/questions-light.jpg" alt="One interview question with quick reply buttons"></td>
</tr>
<tr>
<td align="center"><b>1. Say what you need</b></td>
<td align="center"><b>2. Answer a few short questions</b></td>
</tr>
<tr>
<td><img src="docs/images/brief-light.jpg" alt="The brief: budget, must-haves and a weight for each criterion"></td>
<td><img src="docs/images/progress-light.jpg" alt="Live research progress, one card per stage"></td>
</tr>
<tr>
<td align="center"><b>3. Check your brief and weights</b></td>
<td align="center"><b>4. Watch the research live</b></td>
</tr>
<tr>
<td><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/results-dark.jpg"><img src="docs/images/results-light.jpg" alt="The best match with its score, confidence and reasons"></picture></td>
<td><img src="docs/images/sources-light.jpg" alt="The source drawer with the exact quote behind a value"></td>
</tr>
<tr>
<td align="center"><b>5. A best match, with reasons and confidence</b></td>
<td align="center"><b>6. The exact quote behind each value</b></td>
</tr>
<tr>
<td><img src="docs/images/compare-light.jpg" alt="Two products compared side by side"></td>
<td><img src="docs/images/disputed-light.jpg" alt="A disputed value shown with both sources"></td>
</tr>
<tr>
<td align="center"><b>Compare side by side</b></td>
<td align="center"><b>See both sides when sources disagree</b></td>
</tr>
</table>

<div align="center">

<img src="docs/images/phone-home-light.jpg" alt="The home page on a phone" width="23%">
<img src="docs/images/phone-brief-light.jpg" alt="The brief on a phone" width="23%">
<img src="docs/images/phone-progress-light.jpg" alt="Research progress on a phone" width="23%">
<img src="docs/images/phone-results-dark.jpg" alt="Results on a phone, in the dark theme" width="23%">

<sub>Built for phones too, in light and dark, and checked for accessibility.
Every screen at two widths: <a href="docs/design/ui/README.md">docs/design/ui</a>.</sub>

</div>

## Everything it can do

| | Features |
| --- | --- |
| **Understanding you** | Plain-English requests · category, use, budget and rules detected · criteria made for that product · "What does this mean?" for technical terms · must-haves kept apart from preferences · brands and features ruled out |
| **A smart interview** | One question at a time, the most telling first · rough answers like "medium" understood · questions, skips and off-topic replies handled |
| **Research** | Web search, review sites, Reddit archives and YouTube in parallel · hard-to-read pages read through fallback readers · promotional and repeated comments scored down |
| **Evidence** | Claims with exact quotes · one product matched across names and variants · sources weighted by trust · disputed and unknown values marked · missing facts looked up for the top products |
| **Results** | Must-have filtering · ranking on your weights · chance of being first, and ties · explanations checked against their evidence · compare and instant re-rank · current price and buy link for the top picks |
| **Your account** | Optional sign-in · saved searches · read-only share links · what the app remembers, which you can see and clear · download your data or delete your account · PDF and CSV export |

## How a search works

```mermaid
flowchart LR
    subgraph Understand
        I[intake] --> C[criteria]
    end
    subgraph Ask
        Q[interview]
    end
    subgraph Research
        R[research] --> E[extract] --> M[match] --> V[verify] --> N[enrich]
    end
    subgraph Decide
        D[decide] --> X[explain]
    end
    subgraph Buy
        B[commerce]
    end
    C --> Q --> R
    N --> D
    X --> B
```

| # | Stage | What it does | If it fails | Limit |
| --- | --- | --- | --- | --- |
| 1 | intake | Reads the product type, use, budget, must-haves and exclusions | Keyword rules | 5 s |
| 2 | criteria | Picks the criteria for that product and use, each with a plain definition | A saved or fixed set | 10 s |
| 3 | interview | Asks the most telling question first and stops once your priorities are clear | A fixed question order | 5 s a turn |
| 4 | research | Searches the web, review sites, Reddit archives and YouTube in parallel | The failed source is named in the result | 40 s |
| 5 | extract | Pulls out products and claims, each with its exact quote | That source is skipped | 15 s a source |
| 6 | match | Groups the different names and variants of one product | Close spellings only, or names kept apart | 5 s |
| 7 | verify | Settles one value per criterion by source trust; marks disputed and unknown | Sources ranked by site type | 2 s |
| 8 | enrich | Looks up missing facts for the top products | Nothing added | 20 s |
| 9 | decide | Filters by must-haves, ranks by your weights, measures confidence | A labelled example ranking | 2 s |
| 10 | explain | Says why each top product fits, citing its claims | Fixed sentences from the same facts | 15 s |
| 11 | commerce | Finds a current price and buy link for the top products | A store search link | 15 s |

A whole search stops after 150 seconds and returns the best result so far, marked as partial. The full table of
inputs, outputs and settings is generated from the code: [docs/modules.md](docs/modules.md).

## Architecture

```mermaid
flowchart TB
    U([Shopper]) --> W["Web app<br/>TanStack Start · React 19 · Tailwind"]
    W -- "HTTPS and live progress" --> A["API<br/>FastAPI"]
    A --> P["Pipeline<br/>11 typed stages"]
    P --> L["One LLM wrapper<br/>routing · fallback · context fitting"]
    P --> S["Research<br/>Serper · Reddit archives · YouTube<br/>Jina Reader · Firecrawl"]
    P --> K["Citation check<br/>its own small service"]
    P -. optional .-> DB[("Supabase<br/>Postgres and sign-in")]
    L --> X["xAI Grok<br/>leads"]
    L --> F["Groq · Gemini · Mistral<br/>fallbacks"]
```

- **Typed contracts.** Stages talk only through strict, frozen Pydantic models in
  [backend/app/contracts/](backend/app/contracts/), exported to JSON Schema in [shared/contracts/](shared/contracts/)
  and from there to the frontend's TypeScript types.
- **One door to AI.** Every LLM call states what kind of text it carries. Private and Reddit text go only to providers
  that do not train on it, and the app refuses to start with a setting that breaks this
  ([backend/config/models.yaml](backend/config/models.yaml), [docs/api-setup.md](docs/api-setup.md)).
- **The database is optional.** The pipeline keeps its state in memory and saves at the end.
- **Web text is data.** Pages, posts and comments are wrapped as data, and only schema-shaped answers come back.

| Data in the prompt | AI providers, tried in order |
| --- | --- |
| What you typed (private) | xAI Grok, then Groq |
| Reddit text | xAI Grok, then Groq |
| Public pages, short tasks | xAI Grok, Mistral, Groq |
| Public pages, long tasks | xAI Grok, Gemini, Mistral, Groq |

A failing provider is paused and the next one used. With no key at all, intake uses keyword rules and the app still
runs.

## Engineering quality

| What | Measured at release `sprint-6` (December 2026) |
| --- | --- |
| Automated tests | Over 14,000 across backend, frontend, machine learning, citation service and browser |
| Coverage | Backend and ML scripts: 100% of lines and branches, every exclusion explained |
| Mutation testing of the ranking and checking code | 97.9% of 5,538 planted bugs caught ([report](docs/testing/mutation-report.md)) |
| Accessibility | 34 browser checks with 0 violations |
| Speed on 20 test briefs | All 183 interview turns and all 20 full searches inside their limits ([measure](docs/evaluation/us34-cache-speed.md)) |

Each sprint ends with a QA review of the stories' acceptance criteria, with evidence: [docs/reviews/](docs/reviews/).

### Machine learning, measured honestly

| Part | Result |
| --- | --- |
| Promotion-risk classifier | Held-out F1 0.960, against 0.764 for hand-written rules |
| Citation check | Caught every bad sentence in its test sheet; wrongly rejected 16.7% of good ones |
| Adaptive interview | 12.3% fewer questions in simulation; the 30% target is not met |
| Product matcher | F1 0.25 against 0.40 for fuzzy matching, so fuzzy matching stays the default |

Data, models and their cards: [ml/](ml/) and [ml/MODELS.md](ml/MODELS.md).

## Quick start

You need Git, Python 3.11 or newer and Node 24. **No API keys are needed** to run the app or its tests.

```bash
git clone https://github.com/202401121-cmyk/Group13.git
cd Group13
```

**The fastest look: the web app with sample data**

```bash
cd frontend
npm ci
npm run dev          # http://localhost:3000
```

**The full app: backend and frontend**

```bash
cd backend
python -m venv .venv
source .venv/Scripts/activate        # Windows Git Bash (macOS and Linux: source .venv/bin/activate)
pip install -e ".[dev]"
cp ../.env.example ../.env           # add only the keys you have
cd ../frontend && npm ci && cd ..
python scripts/dev.py                # starts both; add --no-db without a database
```

**One search in the terminal**

```bash
cd backend
python -m app.cli "best laptop for coding under 70k" --no-db
```

`python scripts/doctor.py` checks your machine and prints fixes. The full guide is [docs/setup.md](docs/setup.md).

## Tests and checks

```bash
# backend (from backend/)
ruff check . && ruff format --check .
mypy app evals scripts
pytest -q -m "not live and not timing" --cov
pytest -q -m "timing and not live"
python -m scripts.check_coverage
python -m scripts.coverage_exclusions --check
python -m scripts.export_contracts && git diff --exit-code -- ../shared/contracts

# frontend (from frontend/)
npm ci && npm run lint && npm run typecheck && npm test -- --coverage
npm run build && npm run test:e2e     # once first: npx playwright install chromium

# machine learning (from the root)
pip install -e "backend[dev]" -r ml/requirements.txt
python -m pytest ml/tests -q
```

CI runs on every pull request: the backend on Ubuntu (with a real Postgres) and on Windows, the frontend, the ML
workspace, the quality gate and a secret scan ([ci.yml](.github/workflows/ci.yml)). The main browser journeys run on
every merge ([merge-e2e.yml](.github/workflows/merge-e2e.yml)). Tests never call a live service.

## Project layout

```text
.
├── backend/          # FastAPI app, the 11 stages (app/), settings, evaluations, scripts and tests
├── frontend/         # the web app: TanStack Start, React 19, Tailwind, with mock and live modes
├── nli_service/      # the citation check's own small service
├── ml/               # data, labelling tools, training and model cards
├── shared/contracts/ # JSON Schemas and examples exported from the backend
├── supabase/         # database migrations, with row level security
├── scripts/          # dev.py, doctor.py and helpers
├── docs/             # guides, designs, evaluations, reviews and decisions
└── backlog/          # stories.yaml: the user stories and their acceptance criteria
```

## Privacy and data rules

- What a shopper types goes only to AI providers that do not train on it.
- Reddit text and YouTube comments are kept for less than 24 hours. Reddit usernames are kept only as a salted hash.
- A guest's search is never linked to an account, and never used to remember preferences.
- A signed-in shopper can see and clear what is remembered, download their data and delete their account.
- No keys are in the repository; CI scans every change for leaks.
- Services run on free plans, with one paid exception the Product Owner chose: xAI, with a daily cap in our settings.

## Where the project stands

Of the 51 stories in the backlog, at release `sprint-6` **38 are met** (2 of them on their pull requests only),
**12 are partly met** and **1 was cancelled**; 228 of 246 acceptance criteria pass. Each gap is written down in the
[Sprint 6 release check](docs/reviews/sprint-6-check.md).

Known limits:

- **Live results depend on outside services.** On free AI plans, the release check's search of the hosted site ranked
  nothing because the providers did not answer. A paid lead provider was added afterwards, and a search run locally
  then ranked products with sources and store prices. The hosted site has not been checked again since.
- **Prices are not found for every product,** so some are listed as not checked yet.
- **Some model targets are not met** (see the machine learning table above).

| Sprint | Merged (2026) | Pull requests | Stories met |
| --- | --- | --- | --- |
| 1: the whole path runs end to end | 12 Oct – 4 Nov | 31 | 6 of 7 |
| 2: real research and evidence | 4 – 11 Nov | 48 | 7 of 9 |
| 3: matched products, checked claims, ranking | 11 – 15 Nov | 33 | 6 of 8 |
| 4: smart interview, confidence, sign-in | 15 – 20 Nov | 40 | 5 of 7 |
| 5: memory, missing facts, checked citations | 20 – 29 Nov | 29 | 5 of 7 |
| 6: hardening, measurement, release | 29 Nov – 2 Dec | 31 | 9 of 13 |

## Team

| Member | Role | Main areas |
| --- | --- | --- |
| Om Pandya | ML Engineer, Product Owner, group leader | Backlog, reviews and merges; product matching, the adaptive interview, preference memory |
| Rushiraj Navar | ML Engineer | Source trust, ranking confidence, the citation check, evaluation runners |
| Jhanvi Barot | AI Engineer (LLM integration) | The LLM wrapper, intent detection, criteria, claim extraction, explanations |
| Harshkumar Kodavala | Data & Evaluation Engineer | Test data, recorded-run replay and the quality gate, sign-in and data isolation, metrics |
| Palak Patel | QA Engineer | CI, golden tests, the worst-case suite, sprint review checks |
| Pal Jalodara | Backend Engineer | The walking skeleton, untrusted content, the rubric, failure handling, caching |
| Vaishvi Mehta | Backend Engineer | Database and migrations, Reddit quality, filtering and ranking, rate limits |
| Jenish Kavad | Backend Engineer | Interview and pre-search API, research and fetching, exclusions, evidence API, prices |
| Yashkumar Patel | Frontend Engineer | App shell, request box, research progress, results page, sign-in, compare |
| Manu Pardhan | Frontend Engineer & Testing | Interview chat, rubric editor, confidence and explanation views, accessibility |

**How we work:** one branch per story, the author's own name on every commit, a pull request for every change with CI
green, and a QA review at the end of each sprint. The ten build rules and the Definition of Done are in
[CONTRIBUTING.md](CONTRIBUTING.md).

## Documentation

Start at the **[documentation index](docs/README.md)**.

| To… | Read |
| --- | --- |
| Set up and run everything | [docs/setup.md](docs/setup.md) |
| Get keys and see each service's terms and limits | [docs/api-setup.md](docs/api-setup.md) |
| Understand the modules | [docs/modules.md](docs/modules.md) |
| Use the API | [docs/frontend-api.md](docs/frontend-api.md) |
| Use the database or deploy | [docs/database.md](docs/database.md) · [docs/deploy.md](docs/deploy.md) |
| See the measurements and reviews | [docs/evaluation/](docs/evaluation/) · [docs/testing/](docs/testing/) · [docs/reviews/](docs/reviews/) |
| Contribute | [CONTRIBUTING.md](CONTRIBUTING.md) |

---

<div align="center">
<sub>A student project for IT314 Software Engineering, Group 13.</sub>
</div>
