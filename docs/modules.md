# Modules and their interfaces

Written by `python -m tests.integration.module_table` (from `backend/`) from the code: the stage order,
each stage's input and output contracts (`app/contracts/`), its time limit (`STAGE_TIME_LIMITS_S`) and
the config files its source names. Don't edit it by hand: `tests/integration/test_module_table.py` fails
when it is stale, or when a stage is added without a row (US-35).

Stages talk only through these contracts (D-23). The first three run before a search
(`app/presearch.py`), the next eight in the search, in this order (`app/pipeline.py`). Config names a
file in `backend/config/` or an environment variable. A category, an LLM provider or research's
web-search provider changes in config only: `categories.yaml`, `criteria_fallback.yaml` and
`reddit_categories.yaml` (a category's one Reddit file), `models.yaml` routes, and `research.yaml`
`web_search`. `web_search` is research's alone: enrich's fact searches (D-101), commerce's store-page
search (D-99) and the shopping look-ups keep their own decided order, and each provider can be stopped
by its cap.

| Module | Code | Input | Output | Fallback | Time limit | Config |
|---|---|---|---|---|---|---|
| intake | app/intake/ | IntakeInput | Intent | Keyword rules (categories.yaml) when no provider answers | 5 s | categories.yaml, models.yaml, exclusions.yaml, reddit_quality.yaml |
| criteria | app/criteria/ | CriteriaInput | CriteriaSet | Saved criteria first; then the category's or family's fixed set, else the generic set | 10 s | criteria_fallback.yaml, categories.yaml, models.yaml |
| interview | app/interview/ | InterviewTurn | InterviewStep | The next unasked question in the fixed order; a reply it can't read keeps the usual weight | 5 s a turn | interview_rules.yaml, plain_words.yaml, technical_terms.yaml, models.yaml |
| research | app/research/ | ResearchInput | ResearchResult | A source that fails is skipped and named in the note; the stage failing gives one query, no sources | 40 s | reddit_categories.yaml, reddit_quality.yaml, research.yaml |
| extract | app/extract/ | ExtractInput | ExtractionResult | That source gives no claims; the others are still read | 15 s a source | extract.yaml, models.yaml, categories.yaml, criteria_fallback.yaml, reddit_quality.yaml |
| match | app/entities/ | MatchInput | MatchResult | Fuzzy matching (the trained matcher's baseline); failing that, every name kept apart | 5 s | matcher.yaml, reddit_quality.yaml |
| verify | app/verify/ | VerifyInput | VerifyResult | Tier order in place of trust weighting (trust_method tier_order) | 2 s | community_reading.yaml, trust.yaml |
| enrich | app/enrich/ | EnrichInput | EnrichResult | Nothing added: decide ranks what is known | 20 s | research.yaml, extract.yaml, models.yaml, stores.yaml, criteria_fallback.yaml, reddit_quality.yaml |
| decide | app/decide/ | DecideInput | DecideResult | The example ranking, labelled a sample (fallback_is_example, S4-35) | 2 s | brand_families.yaml, categories.yaml, criteria_fallback.yaml, criterion_units.yaml, exclusions.yaml, extract.yaml |
| explain | app/explain/ | ExplainInput | ExplainResult | Code's paragraph alone (the template), with no evidence sentences | 15 s | nli.yaml, models.yaml |
| commerce | app/commerce/ | CommerceInput | CommerceResult | No offers: a store search link for each product | 15 s | stores.yaml, research.yaml, reddit_quality.yaml |
| memory | app/memory/ | InterviewState, Rubric | RememberedPreference | Nothing recalled and the interview goes on; a failed save loses only that save | 1.5 s of an interview turn | memory.yaml, memory_reference.json, DATABASE_URL, MEMORY |
| db | app/db/ | Intent, SearchResult | SaveOutcome, SearchResult.saved | The search finishes unsaved; after 3 failures the breaker skips it for 30 s | 2 s a call; 15 s for a search's save | DATABASE_URL, DB_TIMEOUT_SECONDS, DB_SAVE_TIMEOUT_SECONDS |
| auth | app/auth/ | Bearer access token | SignedInUser | No token or a bad one is a guest; only the account routes answer 401 | 5 s to fetch the signing keys | SUPABASE_URL |
| llm | app/llm/ | LLMTask, DataClass, Difficulty, prompt, schema | the schema's model, LLMCallRecord | The next provider on the route; none left raises LLMUnavailable, and the stage uses its own fallback | the calling stage's; 30 s a provider attempt (models.yaml) | models.yaml |

## Boundaries

Each has one integration test in `backend/tests/integration/test_module_boundaries.py` that runs both
modules for real, with fakes only at the outside edges: the LLM providers, the internet (an HTTP
transport), the embedding model and the database (Postgres in the one `db` test).

- **intake → criteria:** Intent -> CriteriaInput (`test_intake_to_criteria`)
- **criteria → interview:** CriteriaSet -> InterviewState (`test_criteria_to_interview`)
- **interview → research:** Rubric -> ResearchInput (`test_interview_to_research`)
- **research → extract:** ResearchResult.sources -> ExtractInput, one a source (`test_research_to_extract`)
- **extract → match:** ExtractionResult mentions and claims -> MatchInput (`test_extract_to_match`)
- **match → verify:** MatchResult products and aliases -> VerifyInput (`test_match_to_verify`)
- **verify → enrich:** VerifyResult missing values -> EnrichInput targets (`test_verify_to_enrich`)
- **enrich → decide:** EnrichResult claims, verified again -> DecideInput values (`test_enrich_to_decide`)
- **decide → explain:** DecideResult ranking -> ExplainInput (`test_decide_to_explain`)
- **decide → commerce:** DecideResult top products -> CommerceInput (`test_decide_to_commerce`)
- **intake → llm:** a private call: the shopper's words (`test_intake_to_llm`)
- **criteria → llm:** the brief's data class picks the route: a new category's name is private (`test_criteria_to_llm`)
- **interview → llm:** a reply code can't read, classified as private text (`test_interview_to_llm`)
- **extract → llm:** public pages and Reddit threads, each on its own route (`test_extract_to_llm`)
- **enrich → llm:** the fact call: public passages from the pages found (`test_enrich_to_llm`)
- **explain → llm:** the evidence call: public quotes and product names, never the shopper's words (`test_explain_to_llm`)
- **memory → interview:** RememberedPreference -> InterviewState.remembered (`test_memory_to_interview`)
- **memory → db:** RememberedPreference rows in public.preferences, by user (`test_memory_to_db`)
- **auth → memory:** a checked token's user id -> whose answers the API remembers and recalls (`test_auth_to_memory`)
- **intake → db:** Intent -> the request row, under its signed-in owner or no one (`test_intake_to_db`)
- **pipeline → db:** SearchResult -> a saved row, with no Reddit text (D-53) (`test_pipeline_to_db`)
